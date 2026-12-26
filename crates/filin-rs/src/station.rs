//! Evidence from one AWDL MIF. Never splice different advertisements together.
use crate::awdl::Tlv;

#[derive(Clone, Debug, Default, PartialEq, serde::Serialize)]
pub struct Evidence {
    pub frequency_mhz: Option<u16>,
    pub awdl_ht: Option<Vec<u8>>,
    pub ht_ie: Option<Vec<u8>>,
    pub rates: Option<Vec<u8>>,
    pub extended_rates: Option<Vec<u8>>,
    pub wmm_ie: Option<Vec<u8>>,
    pub vht_ie: Option<Vec<u8>>,
}

impl Evidence {
    pub fn parse(tlvs: &[Tlv<'_>], frequency_mhz: Option<u16>) -> Option<Self> {
        let mut result = Self { frequency_mhz, ..Self::default() };
        let mut container = false;
        for tlv in tlvs {
            match tlv.kind {
                7 => {
                    if result.awdl_ht.is_some() || !(8..=11).contains(&tlv.value.len()) {
                        return None;
                    }
                    result.awdl_ht = Some(tlv.value.to_vec());
                }
                17 if !container => {
                    container = true;
                    let mut rest = tlv.value;
                    while !rest.is_empty() {
                        let [id, n, tail @ ..] = rest else { return None };
                        let (data, next) = tail.split_at_checked(*n as usize)?;
                        rest = next;
                        let slot = match *id {
                            1 if (1..=8).contains(n) => &mut result.rates,
                            50 if *n > 0 => &mut result.extended_rates,
                            45 if *n == 26 => &mut result.ht_ie,
                            191 if *n == 12 => &mut result.vht_ie,
                            221 if data.starts_with(&[0, 0x50, 0xf2, 2]) => {
                                if !matches!((data.get(4..6), *n),
                                    (Some([0, 1]), 7) | (Some([1, 1]), 24)) {
                                    return None;
                                }
                                &mut result.wmm_ie
                            }
                            1 | 50 | 45 | 191 => return None,
                            _ => continue,
                        };
                        if slot.replace(data.to_vec()).is_some() { return None; }
                    }
                }
                17 => return None,
                _ => {}
            }
        }
        (container || result.awdl_ht.is_some()).then_some(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn compressed_ht_is_not_an_ie() {
        let ht = Tlv { kind: 7, value: &[0,0,0x6e,0x11,0x13,255,255,0,0] };
        let result = Evidence::parse(&[ht], Some(5745)).unwrap();
        assert_eq!(result.awdl_ht.unwrap().len(), 9);
        assert!(result.ht_ie.is_none() && result.wmm_ie.is_none() && result.rates.is_none());
    }

    #[test]
    fn one_container_preserves_only_radio_fields() {
        let mut bytes = vec![0, 2, 44, 55, 1, 2, 12, 24, 50, 1, 48, 45, 26];
        bytes.extend(0..26);
        bytes.extend([221,7,0,0x50,0xf2,2,0,1,0]);
        let parse = |bytes: &[u8]| Evidence::parse(&[Tlv { kind: 17, value: bytes }], None);
        let e = parse(&bytes).unwrap();
        assert_eq!(e.ht_ie, Some((0..26).collect()));
        assert_eq!(e.rates, Some(vec![12,24]));
        assert_eq!(e.extended_rates, Some(vec![48]));
        assert_eq!(e.wmm_ie.unwrap().len(), 7);
        assert!(e.frequency_mhz.is_none());
        assert!(parse(&bytes[..bytes.len()-1]).is_none());
        bytes.extend([1,1,12]);
        assert!(parse(&bytes).is_none());
        assert!(parse(&[45,1,0]).is_none());
    }
}

// Reserve best-effort TID 3 only for the explicit kernel binding. Never
// infer a station from a neighbor table entry or a local capability.
pub(crate) fn binding(value: &str, phy: &str) -> Option<[u8; 6]> {
    let mut fields = value.trim_end().split('/');
    if fields.next()? != phy || fields.next()? != "awdlibss0" { return None; }
    let addr = fields.next()?;
    let mut bytes = [0; 6];
    for (b, part) in bytes.iter_mut().zip(addr.split(':')) {
        *b = u8::from_str_radix(part, 16).ok()?;
    }
    if bytes == [0; 6] || bytes[0] & 1 != 0 || crate::introspect::mac_string(bytes) != addr
        || fields.next()? != "3" || fields.next()? != "00:25:00:ff:94:73" || fields.next().is_some()
    { return None; }
    Some(bytes)
}

#[test]
fn only_exact_tx_ba_binding() {
    let param = "phy23/awdlibss0/02:11:22:33:44:55/3/00:25:00:ff:94:73\n";
    assert_eq!(binding(param,"phy23"), Some([2,17,34,51,68,85]));
    assert_eq!(binding(param,"phy24"), None);
    for invalid in [param.replace("/3/", "/0/"), param.replace("02:", "03:"),
        param.replace("00:25:", "02:25:"), param.replace("awdlibss0", "wlo1")] {
        assert_eq!(binding(&invalid,"phy23"), None);
    }
}

pub(crate) fn registered(flags: &str) -> bool {
    let has = |flag: &str| flags.lines().any(|line| line == flag);
    has("IBSS_AWDL") && has("IBSS_EXPLICIT") && has("AUTHORIZED")
        && has("INSERTED") && !has("BLOCK_BA")
}

#[test]
fn require_authorized_awdl_station() {
    let flags = "IBSS_AWDL\nAUTHORIZED\nIBSS_EXPLICIT\nINSERTED\n";
    assert!(registered(flags));
    assert!(!registered(&flags.replace("AUTHORIZED", "UNAUTHORIZED")));
    assert!(!registered(&flags.replace("IBSS_AWDL", "")));
    assert!(!registered(&format!("{flags}BLOCK_BA\n")));
    assert!(!registered(""));
}
