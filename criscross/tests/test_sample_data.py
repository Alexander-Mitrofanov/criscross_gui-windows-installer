from criscross.sample_data import sample_input_path


def test_bundled_sample_csv_exists() -> None:
    p = sample_input_path()
    assert p.is_file()
    first = p.read_text(encoding="utf-8").splitlines()[0]
    assert "Guide_sequence" in first
