from hackwatch.checksums import file_digests


def test_file_digests(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(b"hello")
    digests = file_digests(path)
    assert digests.crc32 == "3610A686"
    assert digests.sha1 == "aaf4c61ddcc5e8a2dabede0f3b482cd9aea9434d"
    assert digests.sha256 == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
