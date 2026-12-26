//! Bounded DNS question decoding. Never retain labels from remote devices.
fn name(packet: &[u8], cursor: &mut usize) -> Option<Vec<u8>> {
    let mut pos = *cursor;
    let mut resume = None;
    let mut wire = Vec::new();
    for _ in 0..128 {
        let n = *packet.get(pos)? as usize;
        if n & 0xc0 == 0xc0 {
            let target = ((n & 63) << 8) | usize::from(*packet.get(pos + 1)?);
            if target < 12 || target >= pos {
                return None;
            }
            resume.get_or_insert(pos + 2);
            pos = target;
            continue;
        }
        if n > 63 || wire.len() + n + 1 > 255 {
            return None;
        }
        wire.extend_from_slice(packet.get(pos..pos + n + 1)?);
        pos += n + 1;
        if n == 0 {
            *cursor = resume.unwrap_or(pos);
            wire.make_ascii_lowercase();
            return Some(wire);
        }
    }
    None
}

pub(crate) fn questions(dns: &[u8]) -> Option<(bool, bool)> {
    if dns.len() < 12 || dns[2] & 0xf8 != 0 {
        return None;
    }
    let count = u16::from_be_bytes([dns[4], dns[5]]);
    if count > 64 {
        return None;
    }
    let mut pos = 12;
    let mut matched = false;
    let mut direct = false;
    const SERVICE: &[u8] = b"\x08_airdrop\x04_tcp\x05local\0";
    for _ in 0..count {
        let q = name(dns, &mut pos)?;
        let fields = dns.get(pos..pos + 4)?;
        pos += 4;
        let class = u16::from_be_bytes([fields[2], fields[3]]);
        let suffix = if q.len() > 1 {
            &q[1 + q[0] as usize..]
        } else {
            &[]
        };
        if class & 0x7fff == 1 && (q == SERVICE || suffix == SERVICE) {
            matched = true;
            direct |= class & 0x8000 != 0;
        }
    }
    Some((matched, direct))
}

// Skip common IPv6 extension headers. Do not interpret fragments as UDP/TCP.
pub(crate) fn transport(frame: &[u8]) -> Option<(u8, &[u8])> {
    if frame.get(12..14)? != [0x86, 0xdd] || frame.get(14)? >> 4 != 6 {
        return None;
    }
    let len = u16::from_be_bytes([*frame.get(18)?, *frame.get(19)?]) as usize;
    let mut data = frame.get(54..54 + len)?;
    let mut proto = frame[20];
    for _ in 0..8 {
        match proto {
            0 | 43 | 60 => {
                let len = (usize::from(*data.get(1)?) + 1) * 8;
                proto = data[0];
                data = data.get(len..)?;
            }
            17 if data.len() >= 8 => {
                let len = u16::from_be_bytes([data[4], data[5]]) as usize;
                return (len >= 8).then_some((proto, data.get(..len)?));
            }
            6 if data.len() >= 20 => return Some((proto, data)),
            _ => return None,
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn compressed_question_and_qu() {
        let mut d = vec![0; 12];
        d[5] = 2;
        d.extend_from_slice(b"\x04_tcp\x05local\0\0\x0c\0\x01\x08_AirDrop\xc0\x0c\0\x0c\x80\x01");
        assert_eq!(questions(&d), Some((true, true)));
        for n in 0..d.len() {
            assert_ne!(questions(&d[..n]), Some((true, true)));
        }
        d[5] = 1;
        assert_eq!(questions(&d), Some((false, false)));
        d.truncate(12);
        d.extend_from_slice(b"\xc0\x0c\0\x0c\0\x01");
        assert_eq!(questions(&d), None);
    }
    #[test]
    fn extension_and_truncation() {
        let mut f = [0; 70];
        f[12..15].copy_from_slice(&[0x86, 0xdd, 0x60]);
        f[19] = 16;
        f[54] = 17;
        f[67] = 8;
        assert_eq!(transport(&f), Some((17, &f[62..])));
        for n in 0..70 {
            assert!(transport(&f[..n]).is_none());
        }
    }
}

// AWDL uses a fixed suffix dictionary, NOT DNS message offsets.
// See Wireshark packet-awdl.c, awdl_tag_service_response.
const DROP: &[u8] = &[0xc0, 7];
const SERVICE: &[u8] = b"\x08_airdrop\x04_tcp\x05local\0";

fn response(owner: &[u8], kind: u8, data: &[u8]) -> Vec<u8> {
    let mut v = ((owner.len() + 1) as u16).to_le_bytes().to_vec();
    v.extend_from_slice(owner);
    v.push(kind);
    v.extend_from_slice(&(data.len() as u32).to_le_bytes());
    v.extend_from_slice(data);
    v
}

pub(crate) fn is_drop_response(v: &[u8]) -> bool {
    let Some(header) = v.get(..2) else {
        return false;
    };
    let n = u16::from_le_bytes([header[0], header[1]]) as usize;
    if n < 3 || v.len() < n + 6 {
        return false;
    }
    let owner = &v[2..n + 1];
    let len = u16::from_le_bytes([v[n + 2], v[n + 3]]) as usize;
    if v.len() != n + 6 + len || !matches!(v[n + 1], 12 | 16 | 33) {
        return false;
    }
    let prefix = 1 + owner[0] as usize;
    let service = |s: &[u8]| {
        s == DROP
            || s.eq_ignore_ascii_case(b"\x08_airdrop\xc0\x0a")
            || s.eq_ignore_ascii_case(b"\x08_airdrop\x04_tcp\xc0\x0c")
    };
    service(owner) || owner.get(prefix..).is_some_and(service)
}

// Publish only records from one complete local announcement. Never mix
// instances or copy mDNS compression pointers into an AWDL action frame.
pub(crate) fn responses(dns: &[u8], host: &str) -> Option<[Vec<u8>; 3]> {
    if dns.len() < 12
        || dns[2] & 0x80 == 0
        || dns[4..6] != [0, 0]
        || host.is_empty()
        || host.len() > 63
    {
        return None;
    }
    let count: usize = dns[6..12]
        .chunks_exact(2)
        .map(|b| u16::from_be_bytes([b[0], b[1]]) as usize)
        .sum();
    if count > 32 {
        return None;
    }
    let mut pos = 12;
    let mut instance = None;
    let mut srv = None;
    let mut txt = None;
    for _ in 0..count {
        let owner = name(dns, &mut pos)?;
        let h = dns.get(pos..pos + 10)?;
        pos += 10;
        let end = pos + u16::from_be_bytes([h[8], h[9]]) as usize;
        let body = dns.get(pos..end)?;
        if h[4..8] == [0; 4] || h[2] & 127 != 0 || h[3] != 1 {
            return None;
        }
        match u16::from_be_bytes([h[0], h[1]]) {
            12 if owner == SERVICE => {
                let target = name(dns, &mut pos)?;
                if pos != end
                    || target.first() != Some(&12)
                    || target.get(13..)? != SERVICE
                    || !target[1..13].iter().all(u8::is_ascii_hexdigit)
                {
                    return None;
                }
                instance = Some(target);
            }
            33 if body.len() > 6 && body[4..6] == 8771u16.to_be_bytes() => {
                pos += 6;
                let target = name(dns, &mut pos)?;
                if pos != end
                    || target[0] as usize != host.len()
                    || !target
                        .get(1..1 + host.len())?
                        .eq_ignore_ascii_case(host.as_bytes())
                    || target.get(1 + host.len()..)? != b"\x05local\0"
                {
                    return None;
                }
                let mut data = body[..6].to_vec();
                data.push(host.len() as u8);
                data.extend_from_slice(host.as_bytes());
                data.extend_from_slice(&[0xc0, 12]);
                srv = Some((owner, data));
            }
            16 if (8..=17).contains(&body.len())
                && body[0] as usize + 1 == body.len()
                && body[1..].starts_with(b"flags=")
                && body[7..].iter().all(u8::is_ascii_digit) =>
            {
                txt = Some((owner, body));
            }
            _ => {}
        }
        pos = end;
    }
    let id = instance?;
    let (srv_owner, data) = srv?;
    let (txt_owner, attrs) = txt?;
    if id != srv_owner || id != txt_owner {
        return None;
    }
    let short = [&id[..13], DROP].concat();
    Some([
        response(DROP, 12, &short),
        response(&short, 33, &data),
        response(&short, 16, attrs),
    ])
}

#[cfg(test)]
mod service_tests {
    use super::*;
    #[test]
    fn local_records_translate_without_dns_offsets() {
        let mut dns = vec![0, 0, 132, 0, 0, 0, 0, 1, 0, 0, 0, 2];
        dns.extend_from_slice(SERVICE);
        dns.extend_from_slice(b"\0\x0c\0\x01\0\0\0\x78\0\x0f\x0c012345abcdef\xc0\x0c");
        dns.extend_from_slice(
            b"\xc0\x2b\0\x21\x80\x01\0\0\0\x78\0\x10\0\0\0\0\x22\x43\x07TestMac\xc0\x1a",
        );
        dns.extend_from_slice(b"\xc0\x2b\0\x10\x80\x01\0\0\0\x78\0\x08\x07flags=6");
        let records = responses(&dns, "TestMac").unwrap();
        assert!(records.iter().all(|r| is_drop_response(r)));
        assert!(records[0].ends_with(b"\x0c012345abcdef\xc0\x07"));
        assert!(records[1].ends_with(b"\x22\x43\x07TestMac\xc0\x0c"));
        assert!(records[2].ends_with(b"\x07flags=6"));
        assert!(!is_drop_response(&response(&[0xc0, 1], 12, b"x")));
        for n in 0..dns.len() {
            assert!(responses(&dns[..n], "TestMac").is_none());
        }
        assert!(responses(&dns, "Other").is_none());
        dns[40] = 0;
        assert!(responses(&dns, "TestMac").is_none());
    }
}
