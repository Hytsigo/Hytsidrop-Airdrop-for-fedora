"""Control de rendimiento sin radio. Ejecutar desde la raíz con python3 docs/ensayo-local.py."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

root = Path.cwd()
target = root / "target"
target.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=target) as name:
    work = Path(name)
    for file in ("Cargo.toml", "Cargo.lock"):
        shutil.copy(root / file, work)
    shutil.copytree(root / "crates", work / "crates")
    src = work / "crates/luftlift-rs/src/server.rs"
    code = src.read_text()
    start = code.index(
        "    fn chunked_upload_completes_on_cpio_trailer_without_http_zero_chunk()"
    )
    end = code.index("    #[test]", start)
    test = code[start:end]
    a = test.index("        let payload_bytes")
    b = test.index("        let client_handle", a)
    test = (
        test[:a]
        + """
        let size = 64 * 1024 * 1024;
        let mut payload_bytes = vec![0u8;size];
        std::fs::File::open("/dev/urandom").unwrap().read_exact(&mut payload_bytes).unwrap();
        let cpio = build_odc_cpio_with_leading_dir(&[("screen.png", &payload_bytes)], true);
        let mut dvzip_clone=Vec::new();
        for block in cpio.chunks(128*1024) {
            if std::env::var_os("ZLIB_TEST").is_some() {
                let mut encoder=flate2::write::ZlibEncoder::new(Vec::new(),flate2::Compression::fast());
                encoder.write_all(block).unwrap();
                let z=encoder.finish().unwrap();
                dvzip_clone.extend_from_slice(&(z.len() as u32).to_be_bytes());
                dvzip_clone.extend_from_slice(&z);
            } else {
                dvzip_clone.extend_from_slice(&(block.len() as u32 | 0x80000000).to_be_bytes());
                dvzip_clone.extend_from_slice(block);
            }
        }
        let started=std::time::Instant::now();
"""
        + test[b:]
    )
    test = test.replace("            dvzip::cpio_to_dvzip_blocks,\n", "")
    test = test.replace(
        'b"hello from iOS without final 0-chunk".to_vec()', "vec![0u8;size]"
    )
    test = test.replace(
        "        let resp = client_handle.join().unwrap();",
        """        let resp = client_handle.join().unwrap();
        let elapsed=started.elapsed().as_secs_f64();
        eprintln!("CONTROL seconds={elapsed:.6} MB/s={:.2}",size as f64/elapsed/1e6);""",
    )
    test = test.replace(
        'assert_eq!(std::fs::read(out_dir.join("screen.png")).unwrap(), payload_bytes);',
        'assert!(std::fs::read(out_dir.join("screen.png")).unwrap()==payload_bytes);',
    )
    src.write_text(code[:start] + test + code[end:])
    env = dict(
        os.environ,
        TMPDIR=name,
        CARGO_TARGET_DIR=str(target / "ensayo-aislado"),
        HYTSIDROP_STREAM="1",
    )
    env.pop("ZLIB_TEST", None)
    for mode in ["stored", "zlib"] * 3:
        current = env.copy()
        if mode == "zlib":
            current["ZLIB_TEST"] = "1"
        print(mode, flush=True)
        subprocess.run(
            [
                "cargo",
                "test",
                "--release",
                "--locked",
                "--offline",
                "-p",
                "luftlift-rs",
                "--lib",
                "chunked_upload_completes_on_cpio_trailer_without_http_zero_chunk",
                "--",
                "--nocapture",
            ],
            cwd=work,
            env=current,
            check=True,
        )
