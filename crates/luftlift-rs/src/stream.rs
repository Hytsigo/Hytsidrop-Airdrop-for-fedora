//! Bounded-memory AirDrop uploads. Stop at the archive trailer because some
//! iOS senders wait for the response before writing the final HTTP chunk.
use crate::plist_impl::AskRequest;
use anyhow::{ensure, Context, Result};
use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io::{self, BufRead, BufReader, Cursor, Read, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

const LIMIT: u64 = 32 << 30;
const BLOCK: u64 = 16 << 20;
const PADDING: usize = 64 << 10;

struct Chunks<R> {
    inner: R,
    remaining: u64,
    budget: u64,
    crlf: bool,
    done: bool,
}

fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, msg)
}

impl<R: BufRead> Read for Chunks<R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        if buf.is_empty() || self.done {
            return Ok(0);
        }
        if self.remaining == 0 {
            if self.crlf {
                let mut end = [0; 2];
                self.inner.read_exact(&mut end)?;
                if end != *b"\r\n" {
                    return Err(invalid("chunk delimiter"));
                }
            }
            let mut line = String::new();
            self.inner.by_ref().take(128).read_line(&mut line)?;
            let size = line
                .strip_suffix("\r\n")
                .ok_or_else(|| invalid("chunk header"))?
                .split(';')
                .next()
                .unwrap_or("");
            if !size.bytes().all(|c| c.is_ascii_hexdigit()) {
                return Err(invalid("chunk size"));
            }
            self.remaining = u64::from_str_radix(size, 16).map_err(|_| invalid("chunk size"))?;
            if self.remaining > self.budget {
                return Err(invalid("upload too large"));
            }
            if self.remaining == 0 {
                self.done = true;
                return Ok(0);
            }
            self.crlf = true;
        }
        let cap = self.remaining.min(buf.len() as u64) as usize;
        let n = self.inner.read(&mut buf[..cap])?;
        if n == 0 {
            return Err(io::ErrorKind::UnexpectedEof.into());
        }
        self.remaining -= n as u64;
        self.budget -= n as u64;
        Ok(n)
    }
}

enum Wire<R> {
    Chunked(Chunks<R>),
    Fixed(io::Take<R>),
}

impl<R: BufRead> Read for Wire<R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        match self {
            Self::Chunked(r) => r.read(buf),
            Self::Fixed(r) => {
                let n = r.read(buf)?;
                if n == 0 && !buf.is_empty() && r.limit() != 0 {
                    return Err(io::ErrorKind::UnexpectedEof.into());
                }
                Ok(n)
            }
        }
    }
}

struct Blocks<R> {
    inner: R,
    decoded: Cursor<Vec<u8>>,
    compressed: Vec<u8>,
}

impl<R: Read> Read for Blocks<R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        if buf.is_empty() {
            return Ok(0);
        }
        if self.decoded.position() == self.decoded.get_ref().len() as u64 {
            let mut h = [0; 4];
            if self.inner.read(&mut h[..1])? == 0 {
                return Ok(0);
            }
            self.inner.read_exact(&mut h[1..])?;
            let word = u32::from_be_bytes(h);
            let size = (word & 0x7fff_ffff) as u64;
            if size == 0 || size > BLOCK {
                return Err(invalid("dvzip length"));
            }
            self.decoded.set_position(0);
            let data = self.decoded.get_mut();
            data.clear();
            if word >> 31 == 1 {
                data.resize(size as usize, 0);
                self.inner.read_exact(data)?;
            } else {
                self.compressed.resize(size as usize, 0);
                self.inner.read_exact(&mut self.compressed)?;
                inflate_block(&self.compressed, data)?;
            }
        }
        self.decoded.read(buf)
    }
}

fn inflate_block(input: &[u8], output: &mut Vec<u8>) -> io::Result<()> {
    use flate2::{Decompress, FlushDecompress, Status};
    let mut decoder = Decompress::new(true);
    loop {
        if output.len() == output.capacity() {
            let cap = (output.capacity() * 2).clamp(32 << 10, BLOCK as usize + 1);
            output.reserve_exact(cap - output.len());
        }
        let (read, written) = (decoder.total_in(), decoder.total_out());
        let status = decoder
            .decompress_vec(&input[read as usize..], output, FlushDecompress::None)
            .map_err(|_| invalid("invalid dvzip zlib stream"))?;
        if output.len() as u64 > BLOCK {
            return Err(invalid("dvzip expansion limit exceeded"));
        }
        if status == Status::StreamEnd {
            if decoder.total_in() == input.len() as u64 && !output.is_empty() {
                return Ok(());
            }
            return Err(invalid("invalid dvzip block payload"));
        }
        if (read, written) == (decoder.total_in(), decoder.total_out()) {
            return Err(invalid("incomplete dvzip zlib stream"));
        }
    }
}

struct Gzip<R: BufRead>(Option<flate2::bufread::GzDecoder<R>>);

impl<R: BufRead> Read for Gzip<R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        if buf.is_empty() {
            return Ok(0);
        }
        while let Some(member) = &mut self.0 {
            let n = member.read(buf)?;
            if n != 0 {
                return Ok(n);
            }
            let mut inner = self.0.take().unwrap().into_inner();
            if inner.fill_buf()?.is_empty() {
                break;
            }
            self.0 = Some(flate2::bufread::GzDecoder::new(inner));
        }
        Ok(0)
    }
}

struct Prefixed<R> {
    prefix: Cursor<[u8; 2]>,
    wire: Wire<R>,
}

impl<R: BufRead> Read for Prefixed<R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        if self.prefix.position() < 2 {
            self.prefix.read(buf)
        } else {
            self.wire.read(buf)
        }
    }
}

enum Archive<R: BufRead> {
    Plain(Prefixed<R>),
    Gzip(Gzip<BufReader<Prefixed<R>>>),
    Dvzip(Blocks<Wire<R>>),
}

impl<R: BufRead> Read for Archive<R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        match self {
            Self::Plain(r) => r.read(buf),
            Self::Gzip(r) => r.read(buf),
            Self::Dvzip(r) => r.read(buf),
        }
    }
}

impl<R: BufRead> Archive<R> {
    fn finish(&mut self, chunked: bool) -> Result<()> {
        // Verify the current compression unit, but do not request another HTTP
        // chunk from a sender that may be waiting for our response.
        let tail: &mut dyn Read = if chunked {
            match self {
                Self::Plain(r) => {
                    let Wire::Chunked(wire) = &mut r.wire else {
                        unreachable!()
                    };
                    let left = wire.remaining;
                    return check_padding(&mut wire.take(left));
                }
                Self::Gzip(r) => r.0.as_mut().context("missing gzip member")?,
                Self::Dvzip(r) => &mut r.decoded,
            }
        } else {
            self
        };
        check_padding(tail)
    }
}

fn check_padding(reader: &mut (impl Read + ?Sized)) -> Result<()> {
    let mut buf = [0; 4096];
    let mut left = PADDING;
    loop {
        let n = reader.read(&mut buf)?;
        if n == 0 {
            return Ok(());
        }
        ensure!(
            n <= left && buf[..n].iter().all(|&b| b == 0),
            "invalid cpio padding"
        );
        left -= n;
    }
}

struct Staged(PathBuf);
impl Drop for Staged {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn temp_file(dir: &Path) -> io::Result<(Staged, File)> {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    for _ in 0..4096 {
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let path = dir.join(format!(".hytsidrop-{}-{id}.part", std::process::id()));
        match OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open(&path)
        {
            Ok(file) => return Ok((Staged(path), file)),
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e),
        }
    }
    Err(invalid("could not allocate staging file"))
}

fn octal(bytes: &[u8]) -> Result<u64> {
    ensure!(
        bytes.iter().all(|b| matches!(b, b'0'..=b'7')),
        "invalid octal field"
    );
    Ok(u64::from_str_radix(std::str::from_utf8(bytes)?, 8)?)
}

fn relative(path: &str) -> &str {
    path.trim_start_matches("./")
}

fn next_member(archive: &mut impl Read) -> Result<u8> {
    // A second CPIO member may start immediately or after archive padding.
    let mut byte = [0];
    for _ in 0..=PADDING {
        archive
            .read_exact(&mut byte)
            .context("missing accepted files after cpio trailer")?;
        if byte[0] != 0 {
            return Ok(byte[0]);
        }
    }
    anyhow::bail!("excess cpio member padding")
}

// CPIO old ASCII and afio large ASCII share an unpadded entry layout.
// Offsets follow libarchive archive_read_support_format_cpio.c.
fn entry_header(input: &mut impl Read) -> Result<(u64, u64, u64)> {
    let mut h = [0; 116];
    input.read_exact(&mut h[..76])?;
    if &h[..6] == b"070707" {
        return Ok((octal(&h[18..24])?, octal(&h[59..65])?, octal(&h[65..76])?));
    }
    ensure!(&h[..6] == b"070727", "unsupported cpio header");
    input.read_exact(&mut h[76..])?;
    ensure!(
        [h[30], h[85], h[98], h[115]] == *b"mns:",
        "invalid afio markers"
    );
    for field in [&h[6..30], &h[31..85], &h[86..98], &h[99..115]] {
        ensure!(
            field.iter().all(u8::is_ascii_hexdigit),
            "invalid afio digits"
        );
    }
    ensure!(
        &h[90..98] == b"00000000",
        "unsupported afio flags or extension"
    );
    let namesize = u64::from_str_radix(std::str::from_utf8(&h[86..90])?, 16)?;
    let size = u64::from_str_radix(std::str::from_utf8(&h[99..115])?, 16)?;
    ensure!(size <= LIMIT, "entry too large");
    Ok((octal(&h[31..37])?, namesize, size))
}

pub(crate) struct StagedUpload(Vec<(Staged, String, usize)>);

pub(crate) fn stage<R: BufRead>(
    input: R,
    headers: &HashMap<String, String>,
    dir: &Path,
    ask: &AskRequest,
) -> Result<StagedUpload> {
    ensure!((1..=4096).contains(&ask.files.len()), "invalid file count");
    let mut wire = match (
        headers.get("transfer-encoding"),
        headers.get("content-length"),
    ) {
        (Some(te), None) if te.eq_ignore_ascii_case("chunked") => Wire::Chunked(Chunks {
            inner: input,
            remaining: 0,
            budget: LIMIT,
            crlf: false,
            done: false,
        }),
        (None, Some(cl)) => {
            ensure!(
                !cl.is_empty() && cl.bytes().all(|b| b.is_ascii_digit()),
                "invalid content length"
            );
            let n = cl.parse::<u64>()?;
            ensure!(n <= LIMIT, "upload too large");
            Wire::Fixed(input.take(n))
        }
        _ => anyhow::bail!("invalid upload framing"),
    };
    let chunked = matches!(wire, Wire::Chunked(_));
    let content = headers.get("content-type").context("missing upload type")?;
    let mut archive = if content.eq_ignore_ascii_case("application/x-dvzip") {
        Archive::Dvzip(Blocks {
            inner: wire,
            decoded: Cursor::new(Vec::new()),
            compressed: Vec::new(),
        })
    } else {
        ensure!(
            content.eq_ignore_ascii_case("application/x-cpio"),
            "unsupported upload"
        );
        let mut prefix = [0; 2];
        wire.read_exact(&mut prefix)?;
        let input = Prefixed {
            prefix: Cursor::new(prefix),
            wire,
        };
        if prefix == [0x1f, 0x8b] {
            Archive::Gzip(Gzip(Some(flate2::bufread::GzDecoder::new(BufReader::new(
                input,
            )))))
        } else {
            Archive::Plain(input)
        }
    };
    let mut remaining: Vec<_> = ask.files.iter().collect();
    let mut staged = Vec::with_capacity(remaining.len());
    let mut total = 0;
    let mut buffer = vec![0; 256 * 1024];
    let mut next = None;
    for _ in 0..16384 {
        let (mode, namesize, size) = match next.take() {
            Some(b) => entry_header(&mut Cursor::new([b]).chain(&mut archive))?,
            None => entry_header(&mut archive)?,
        };
        let mode = mode & 0o170000;
        ensure!((2..=4096).contains(&namesize), "invalid filename length");
        let mut name = vec![0; namesize as usize];
        archive.read_exact(&mut name)?;
        ensure!(
            name.pop() == Some(0) && !name.contains(&0),
            "invalid filename"
        );
        let path = std::str::from_utf8(&name)?;
        if path == "TRAILER!!!" {
            ensure!(size == 0, "invalid cpio trailer");
            if remaining.is_empty() {
                archive.finish(chunked)?;
                return Ok(StagedUpload(staged));
            }
            next = Some(next_member(&mut archive)?);
            continue;
        }
        let path = relative(path);
        let directory = mode == 0o040000 && size == 0;
        if directory && matches!(path, "" | ".") {
            continue;
        }
        ensure!(
            !path.chars().any(char::is_control)
                && path.split('/').all(|c| !matches!(c, "" | "." | "..")),
            "unsafe archive path"
        );
        if directory {
            continue;
        }
        ensure!(mode == 0o100000, "only regular files supported");
        ensure!(size <= LIMIT - total, "uncompressed limit exceeded");
        total += size;
        let leaf = path.rsplit('/').next().context("empty path")?;
        let mut seen = false;
        let matched = remaining
            .iter()
            .enumerate()
            .filter_map(|(index, f)| {
                let has_bom = !f.file_bom_path.is_empty();
                if f.file_name != leaf || (has_bom && relative(&f.file_bom_path) != path) {
                    return None;
                }
                seen = true;
                if f.file_size != 0 && f.file_size != size {
                    return None;
                }
                // A wildcard must not consume a file with a more specific approval.
                Some(((!has_bom, f.file_size == 0), index))
            })
            .min()
            .map(|(_, index)| index);
        if !seen && leaf.starts_with("._") {
            ensure!(
                io::copy(&mut archive.by_ref().take(size), &mut io::sink())? == size,
                "truncated AppleDouble entry"
            );
            continue;
        }
        let matched = matched.context(if seen {
            "file size mismatch"
        } else {
            "unapproved file"
        })?;
        remaining.swap_remove(matched);
        ensure!(leaf.len() <= 255, "filename too long");
        let (temp, mut dest) = temp_file(dir)?;
        staged.push((temp, leaf.to_string(), usize::try_from(size)?));
        let mut left = size;
        while left > 0 {
            let n = left.min(buffer.len() as u64) as usize;
            archive.read_exact(&mut buffer[..n])?;
            dest.write_all(&buffer[..n])?;
            left -= n as u64;
        }
        dest.sync_data()?;
    }
    anyhow::bail!("too many archive entries")
}

impl StagedUpload {
    pub(crate) fn commit(self, dir: &Path) -> Result<Vec<(PathBuf, usize)>> {
        commit(dir, self.0)
    }
}

fn commit(dir: &Path, staged: Vec<(Staged, String, usize)>) -> Result<Vec<(PathBuf, usize)>> {
    // Publish without overwriting. Roll back links made by this batch on any
    // error, including a failed directory sync.
    struct Published(Vec<(PathBuf, usize)>);
    impl Drop for Published {
        fn drop(&mut self) {
            for (path, _) in &self.0 {
                let _ = fs::remove_file(path);
            }
        }
    }

    let target = File::open(dir)?;
    let mut saved = Published(Vec::with_capacity(staged.len()));
    for (temp, name, size) in &staged {
        for n in 0..10000 {
            let path = dir.join(if n == 0 {
                name.clone()
            } else {
                numbered_filename(name, n)
            });
            match fs::hard_link(&temp.0, &path) {
                Ok(()) => {
                    saved.0.push((path, *size));
                    break;
                }
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists && n < 9999 => continue,
                Err(e) => return Err(e.into()),
            }
        }
    }
    drop(staged);
    target.sync_all()?;
    Ok(std::mem::take(&mut saved.0))
}

fn numbered_filename(name: &str, n: u32) -> String {
    let numbered = crate::server::numbered_filename(name, n);
    if numbered.len() <= 255 {
        return numbered;
    }
    let stem = Path::new(name)
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or(name);
    let suffix = &numbered[stem.len()..];
    let (stem, suffix) = if suffix.len() < 255 {
        (stem, suffix.to_owned())
    } else {
        (name, format!(" ({n})"))
    };
    let mut keep = 255 - suffix.len();
    while !stem.is_char_boundary(keep) {
        keep -= 1;
    }
    format!("{}{suffix}", &stem[..keep])
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::plist_impl::AskFile;

    fn receive(
        input: impl BufRead,
        headers: &HashMap<String, String>,
        dir: &Path,
        ask: &AskRequest,
    ) -> Result<Vec<(PathBuf, usize)>> {
        stage(input, headers, dir, ask)?.commit(dir)
    }

    fn ask(size: u64) -> AskRequest {
        AskRequest {
            transfer_id: String::new(),
            transfer_type: String::new(),
            sender_computer_name: String::new(),
            sender_model_name: String::new(),
            bundle_id: String::new(),
            files: vec![AskFile {
                file_name: "video.mov".into(),
                file_bom_path: "./video.mov".into(),
                file_size: size,
                file_type: String::new(),
            }],
        }
    }
    fn folder(tag: &str) -> PathBuf {
        let p = std::env::temp_dir().join(format!("hytsidrop-{tag}-{}", std::process::id()));
        fs::create_dir(&p).unwrap();
        p
    }
    fn afio(size: u64) -> Vec<u8> {
        format!(
            "070727{:024x}m100644{:016x}00000001{:024x}n000c00000000s{size:016x}:./video.mov\0",
            1, 0, 0
        )
        .into_bytes()
    }

    #[test]
    fn afio_boundaries_and_bad_fields() {
        for size in [1 << 33, 15_000_000_000, LIMIT] {
            let h = afio(size);
            assert_eq!(
                entry_header(&mut h.as_slice()).unwrap(),
                (0o100644, 12, size)
            );
        }
        assert!(entry_header(&mut afio(u64::MAX).as_slice()).is_err());
        for i in [30, 85, 94, 98, 99, 115] {
            let mut bad = afio(100);
            bad[i] = b'!';
            assert!(entry_header(&mut bad.as_slice()).is_err());
        }
    }

    #[test]
    fn afio_stream_with_odc_trailer() {
        let p = folder("afio");
        let mut bytes = afio(4);
        bytes.extend(b"test");
        bytes.extend(crate::cpio::build_odc_cpio(&[]));
        let h = HashMap::from([
            ("content-length".into(), bytes.len().to_string()),
            ("content-type".into(), "application/x-cpio".into()),
        ]);
        let files = receive(bytes.as_slice(), &h, &p, &ask(4)).unwrap();
        assert_eq!(fs::read(&files[0].0).unwrap(), b"test");
        fs::remove_dir_all(p).unwrap();
    }

    #[test]
    fn chunked_without_zero_and_no_overwrite() {
        let p = folder("chunks");
        let data = b"video data";
        let archive = crate::cpio::build_odc_cpio_with_leading_dir(&[("./video.mov", data)], true);
        let wire = crate::dvzip::cpio_to_dvzip_blocks(&archive, 3);
        let mut encoded = Vec::new();
        for part in wire.chunks(7) {
            write!(encoded, "{:x}\r\n", part.len()).unwrap();
            encoded.extend_from_slice(part);
            encoded.extend_from_slice(b"\r\n");
        }
        let h = HashMap::from([
            ("transfer-encoding".into(), "chunked".into()),
            ("content-type".into(), "application/x-dvzip".into()),
        ]);
        fs::write(p.join("video.mov"), b"old").unwrap();
        let files = receive(encoded.as_slice(), &h, &p, &ask(0)).unwrap();
        assert_eq!(fs::read(&files[0].0).unwrap(), data);
        assert_eq!(fs::read(p.join("video.mov")).unwrap(), b"old");
        assert!(receive(&encoded[..encoded.len() / 2], &h, &p, &ask(0)).is_err());
        assert!(receive(encoded.as_slice(), &h, &p, &ask(2)).is_err());
        assert_eq!(fs::read_dir(&p).unwrap().count(), 2);
        fs::remove_dir_all(p).unwrap();
    }
    #[test]
    fn reject_unapproved_and_truncated() {
        let p = folder("bad");
        for name in ["other.mov", "video.mov"] {
            let mut archive = crate::cpio::build_odc_cpio(&[(name, b"test")]);
            if name == "video.mov" {
                archive.truncate(archive.len() - 5);
            }
            let h = HashMap::from([
                ("content-length".into(), archive.len().to_string()),
                ("content-type".into(), "application/x-cpio".into()),
            ]);
            assert!(receive(archive.as_slice(), &h, &p, &ask(4)).is_err());
            assert_eq!(fs::read_dir(&p).unwrap().count(), 0);
        }
        fs::remove_dir(p).unwrap();
    }

    fn fixed(content_type: &str, length: usize) -> HashMap<String, String> {
        HashMap::from([
            ("content-length".into(), length.to_string()),
            ("content-type".into(), content_type.into()),
        ])
    }

    fn gzip(data: &[u8]) -> Vec<u8> {
        let mut enc = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::fast());
        enc.write_all(data).unwrap();
        enc.finish().unwrap()
    }

    #[test]
    fn ten_movs_across_cpio_members_and_mixed_dvzip_blocks() {
        let paths: Vec<_> = (0..10).map(|i| format!("./camera-{i}/Tóma.MOV")).collect();
        let payloads: Vec<_> = (0..10).map(|i| vec![i as u8; 2048 + i]).collect();
        let entries: Vec<_> = paths
            .iter()
            .zip(&payloads)
            .map(|(path, data)| (path.as_str(), data.as_slice()))
            .collect();
        let mut manifest = ask(0);
        manifest.files = entries
            .iter()
            .map(|&(path, data)| AskFile {
                file_name: "Tóma.MOV".into(),
                file_bom_path: path.into(),
                file_size: data.len() as u64,
                file_type: String::new(),
            })
            .collect();
        // The first manifest item is pathless; it must only match the last
        // archive entry once the specific approvals have been consumed.
        manifest.files.rotate_right(1);
        manifest.files[0].file_bom_path.clear();
        manifest.files[0].file_size = 0;
        let mut cpio = crate::cpio::build_odc_cpio_with_leading_dir(&entries[..6], true);
        cpio.extend([0; 31]);
        let split = cpio.len() + 27; // Split a CPIO header across gzip members.
        cpio.extend(crate::cpio::build_odc_cpio(&entries[6..]));

        let mut mixed = Vec::new();
        for (i, block) in cpio.chunks(2051).enumerate() {
            if i % 2 == 0 {
                mixed.extend(crate::dvzip::cpio_to_dvzip(block));
            } else {
                mixed.extend((0x8000_0000 | block.len() as u32).to_be_bytes());
                mixed.extend(block);
            }
        }
        let mut gz = gzip(&cpio[..split]);
        gz.extend(gzip(&cpio[split..]));
        for (i, (kind, body)) in [
            ("application/x-cpio", &cpio),
            ("application/x-cpio", &gz),
            ("application/x-dvzip", &mixed),
        ]
        .into_iter()
        .enumerate()
        {
            let p = folder(&format!("batch-{i}"));
            fs::write(p.join("Tóma.MOV"), b"existing").unwrap();
            let mut wire = Vec::new();
            for chunk in body.chunks(73) {
                write!(wire, "{:x}\r\n", chunk.len()).unwrap();
                wire.extend(chunk);
                wire.extend(b"\r\n");
            }
            let headers = HashMap::from([
                ("transfer-encoding".into(), "chunked".into()),
                ("content-type".into(), kind.into()),
            ]);
            assert!(receive(&wire[..wire.len() / 2], &headers, &p, &manifest).is_err());
            assert_eq!(fs::read_dir(&p).unwrap().count(), 1);
            let saved = receive(wire.as_slice(), &headers, &p, &manifest).unwrap();
            assert_eq!(saved.len(), 10);
            for (j, ((path, size), payload)) in saved.iter().zip(&payloads).enumerate() {
                assert_eq!(path, &p.join(format!("Tóma ({}).MOV", j + 1)));
                assert_eq!(*size, payload.len());
                assert_eq!(&fs::read(path).unwrap(), payload);
            }
            assert_eq!(fs::read(p.join("Tóma.MOV")).unwrap(), b"existing");
            assert_eq!(fs::read_dir(&p).unwrap().count(), 11);
            fs::remove_dir_all(p).unwrap();
        }
    }

    #[test]
    fn rejects_corrupt_compression_and_fixed_length_tails() {
        let p = folder("integrity");
        let raw = crate::cpio::build_odc_cpio(&[("./video.mov", b"test")]);
        let mut bad_gz = gzip(&raw);
        let crc = bad_gz.len() - 8;
        bad_gz[crc] ^= 1;
        let mut truncated_gz = gzip(&raw);
        truncated_gz.pop();
        for body in [bad_gz, truncated_gz] {
            let headers = fixed("application/x-cpio", body.len());
            assert!(receive(body.as_slice(), &headers, &p, &ask(4)).is_err());
        }
        let mut good_dv = crate::dvzip::cpio_to_dvzip(&raw);
        assert!(stage(good_dv.as_slice(), &fixed("application/x-dvzip", good_dv.len()), &p, &ask(4)).is_ok());
        let mut bad_dv = good_dv.clone();
        *bad_dv.last_mut().unwrap() ^= 1;
        let mut truncated_dv = good_dv.clone();
        truncated_dv.pop();
        truncated_dv[..4].copy_from_slice(&((good_dv.len() - 5) as u32).to_be_bytes());
        good_dv.push(0);
        let framed = (good_dv.len() - 4) as u32;
        good_dv[..4].copy_from_slice(&framed.to_be_bytes());
        for body in [bad_dv, truncated_dv, good_dv] {
            let headers = fixed("application/x-dvzip", body.len());
            assert!(receive(body.as_slice(), &headers, &p, &ask(4)).is_err());
        }
        assert!(receive(raw.as_slice(), &fixed("application/x-cpio", raw.len() + 1), &p, &ask(4)).is_err());
        let doubled = [&raw[..], &raw[..]].concat();
        assert!(receive(doubled.as_slice(), &fixed("application/x-cpio", doubled.len()), &p, &ask(4)).is_err());
        assert_eq!(fs::read_dir(&p).unwrap().count(), 0);
        fs::remove_dir(p).unwrap();
    }

    #[test]
    fn rejects_oversized_wire_and_block_headers_before_reading_payload() {
        let p = folder("limits");
        let chunked = HashMap::from([
            ("transfer-encoding".into(), "chunked".into()),
            ("content-type".into(), "application/x-cpio".into()),
        ]);
        let wire = format!("{:x}\r\n", LIMIT + 1);
        let err = receive(wire.as_bytes(), &chunked, &p, &ask(4)).unwrap_err();
        assert_eq!(err.to_string(), "upload too large");

        let dvzip = (BLOCK as u32 + 1).to_be_bytes();
        let headers = fixed("application/x-dvzip", dvzip.len());
        let err = receive(dvzip.as_slice(), &headers, &p, &ask(4)).unwrap_err();
        assert_eq!(err.to_string(), "dvzip length");
        fs::remove_dir(p).unwrap();
    }

    #[test]
    fn validates_paths_and_rolls_back_a_failed_publish() {
        let p = folder("rollback");
        let mut manifest = ask(4);
        manifest.files[0].file_bom_path.clear();
        let unsafe_path = crate::cpio::build_odc_cpio(&[("./a/../video.mov", b"test")]);
        assert!(receive(unsafe_path.as_slice(), &fixed("application/x-cpio", unsafe_path.len()), &p, &manifest).is_err());

        let existing = "é".repeat(125) + "x.MOV";
        manifest.files[0].file_name = existing.clone();
        manifest.files.push(ask(4).files.remove(0));
        let cpio = crate::cpio::build_odc_cpio(&[(&existing, b"test"), ("./video.mov", b"data")]);
        fs::write(p.join(&existing), b"existing").unwrap();
        let staged = stage(cpio.as_slice(), &fixed("application/x-cpio", cpio.len()), &p, &manifest).unwrap();
        fs::remove_file(&staged.0[1].0.0).unwrap();
        assert!(staged.commit(&p).is_err());
        assert_eq!(fs::read_dir(&p).unwrap().count(), 1);
        assert_eq!(fs::read(p.join(&existing)).unwrap(), b"existing");
        let saved = receive(cpio.as_slice(), &fixed("application/x-cpio", cpio.len()), &p, &manifest).unwrap();
        assert!(saved[0].0.ends_with("é".repeat(123) + " (1).MOV"));
        assert_eq!(fs::read(&saved[0].0).unwrap(), b"test");
        fs::remove_dir_all(p).unwrap();
    }

    #[test]
    #[ignore = "writes a temporary 600 MiB file"]
    fn large_upload() {
        let p = folder("large");
        verify_upload(p, 600 * 1024 * 1024u64);
    }

    #[test]
    #[ignore = "writes a temporary 15 GB file"]
    fn afio_video_15gb() {
        verify_upload(folder("15gb"), 15_000_000_000);
    }

    fn verify_upload(p: PathBuf, size: u64) {
        let mut head = crate::cpio::build_odc_cpio(&[("./video.mov", b"")]);
        let trailer = head.split_off(76 + 12);
        if size >= 1 << 33 {
            head = afio(size);
        } else {
            head[65..76].copy_from_slice(format!("{size:011o}").as_bytes());
        }
        let body = Cursor::new(head.clone())
            .chain(io::repeat(42).take(size))
            .chain(Cursor::new(trailer.clone()));
        let h = HashMap::from([
            (
                "content-length".into(),
                (size + (head.len() + trailer.len()) as u64).to_string(),
            ),
            ("content-type".into(), "application/x-cpio".into()),
        ]);
        let files = receive(io::BufReader::new(body), &h, &p, &ask(size)).unwrap();
        assert_eq!(fs::metadata(&files[0].0).unwrap().len(), size);
        fs::remove_dir_all(p).unwrap();
    }
}
