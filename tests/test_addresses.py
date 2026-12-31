import pytest

from traffic.addresses import check_address, without_secrets
from traffic.problem import Problem


@pytest.mark.parametrize("address", ["rtsp://admin:pass@192.168.1.20:554/live", "http://192.168.1.20/video?user=a", "https://example.org/live.m3u8", "0", "12", " 0 "])
def test_good_addresses(address):
    assert check_address(address) == address.strip()


@pytest.mark.parametrize("address", [None, 5, "", "file:///etc/passwd", "C:\\video.mp4", "/home/me/video.mp4", "video.mp4", "rtsp://", "rtsp://camera:port/x", "http://a b/c", "concat:a|b", "sample:../main.py", "sample:nothing.mp4", "-1"])
def test_files_and_nonsense_are_refused(address):
    with pytest.raises(Problem):
        check_address(address)


def test_password_and_keys_are_hidden():
    assert without_secrets("rtsp://admin:p@ss@camera:554/live") == "rtsp://admin:***@camera:554/live"
    assert without_secrets("http://camera/video?key=abc&size=2") == "http://camera/video?key=***&size=***"
    assert without_secrets("rtsp://camera/live") == "rtsp://camera/live"
    assert without_secrets("0") == "0"
