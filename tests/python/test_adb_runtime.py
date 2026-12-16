from pathlib import Path
import sys
import pytest
import adb_runtime as adb


def test_bundle_wins_over_system_path(tmp_path, monkeypatch):
    monkeypatch.setattr(adb.app_paths, 'resource_root', lambda: tmp_path)
    path = adb.bundled_adb()
    path.parent.mkdir()
    path.write_bytes(b'fixture')
    monkeypatch.setattr(adb.shutil, 'which', lambda _: '/unrelated/adb')
    assert adb.adb_executable() == str(path)
    assert adb.adb_available()


def test_windows_bundle_stages_adb_and_dlls_outside_install(tmp_path, monkeypatch):
    install = tmp_path / 'installed app'
    cache = tmp_path / 'user cache'
    monkeypatch.setattr(adb.app_paths, 'resource_root', lambda: install)
    monkeypatch.setattr(adb.app_paths, 'cache_dir', lambda: cache)
    monkeypatch.setattr(adb.sys, 'platform', 'win32')
    monkeypatch.setattr(adb.sys, 'frozen', True, raising=False)
    path = adb.bundled_adb()
    path.parent.mkdir(parents=True)
    path.write_bytes(b'adb')
    (path.parent / 'AdbWinApi.dll').write_bytes(b'dll')

    staged = Path(adb.adb_executable())
    assert staged.is_relative_to(cache)
    assert staged.read_bytes() == b'adb'
    assert staged.with_name('AdbWinApi.dll').read_bytes() == b'dll'
    assert adb.adb_executable() == str(staged)


def test_frozen_package_cannot_hide_missing_adb_with_host_install(tmp_path, monkeypatch):
    monkeypatch.setattr(adb.app_paths, 'resource_root', lambda: tmp_path)
    monkeypatch.setattr(adb.sys, 'platform', 'darwin')
    monkeypatch.setattr(adb.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(adb.shutil, 'which', lambda _: '/unrelated/adb')
    with pytest.raises(FileNotFoundError):
        adb.adb_executable()


def test_empty_macos_usb_enumeration_means_no_devices(monkeypatch):
    from types import SimpleNamespace
    import adb_runtime
    monkeypatch.setattr(adb_runtime.sys,'platform','darwin')
    monkeypatch.setattr(adb_runtime.subprocess,'run',lambda *args,**kwargs:SimpleNamespace(stdout=b'',returncode=0))
    assert adb_runtime.usb_android_devices()==[]


def darwin_device(vendor, product, serial='', name='USB Device', interfaces=(), device_class=0):
    return {
        'idVendor': vendor,
        'idProduct': product,
        'bDeviceClass': device_class,
        'USB Serial Number': serial,
        'USB Product Name': name,
        'IORegistryEntryChildren': [
            {
                'bInterfaceClass': cls,
                'bInterfaceSubClass': sub,
                'bInterfaceProtocol': proto,
                'USB Interface Name': iname,
            }
            for cls, sub, proto, iname in interfaces
        ],
    }


def test_darwin_classifier_detects_lenovo_y700_mtp_ptp_adb_and_product_hint():
    mtp = adb._classify_darwin_usb_devices([
        darwin_device(0x17ef, 0x7e77, 'HA1ABCDE', 'Lenovo TB320FC', [(0xff, 0xff, 0xff, 'MTP')])
    ])
    assert mtp[0]['has_mtp_interface'] is True

    ptp = adb._classify_darwin_usb_devices([
        darwin_device(0x17ef, 0x7e77, '', 'Lenovo USB Device', [(0x06, 0x01, 0x01, 'Still Image')])
    ])
    assert ptp[0]['has_mtp_interface'] is True

    adb_only = adb._classify_darwin_usb_devices([
        darwin_device(0x17ef, 0x7e77, 'HA1ABCDE', 'Lenovo USB Device', [(0xff, 0x42, 0x01, 'ADB Interface')])
    ])
    assert adb_only[0]['has_adb_interface'] is True

    hinted = adb._classify_darwin_usb_devices([
        darwin_device(0x17ef, 0x7e77, 'HA1ABCDE', 'Legion Y700', [])
    ])
    assert hinted[0]['label'] == 'Legion Y700'


def test_darwin_classifier_accepts_charging_google_and_rejects_lenovo_peripherals():
    google = adb._classify_darwin_usb_devices([darwin_device(0x18d1, 0x4ee1, '', 'Pixel', [])])
    assert len(google) == 1

    keyboard = darwin_device(0x17ef, 0x6009, 'K123', 'Lenovo Keyboard', [(0x03, 0x01, 0x01, 'HID Keyboard')])
    ethernet = darwin_device(0x17ef, 0x7205, 'E123', 'Lenovo Ethernet', [(0x02, 0x06, 0x00, 'CDC Control'), (0x0a, 0x00, 0x00, 'CDC Data')])
    hub = darwin_device(0x17ef, 0x1000, '', 'Lenovo Hub', [(0x09, 0x00, 0x00, 'Hub')], device_class=0x09)
    assert adb._classify_darwin_usb_devices([keyboard, ethernet, hub]) == []


def test_windows_classifier_detects_y700_merges_composite_adb_and_ignores_noise():
    wpd = [{
        'instance_id': r'SWD\WPDBUSENUM\_??_USB#VID_17EF&PID_7E77#HA1ABCDE#{6ac27878-a6fa-4155-ba85-f98f491d4f33}',
        'name': 'Lenovo Legion Y700',
    }, {
        'instance_id': r'SWD\WPDBUSENUM\_??_USB#VID_05AC&PID_12A8#APPLE SERIAL#{abcdef}',
        'name': 'Apple iPhone',
    }, {
        'instance_id': r'SWD\WPDBUSENUM\_??_USB#VID_04A9&PID_3210#CANON123#{abcdef}',
        'name': 'Canon Digital Camera',
    }, {
        'instance_id': r'SWD\WPDBUSENUM\_??_STORAGE#VOLUME#{abcdef}',
        'name': 'Storage',
    }]
    usb = [{
        'instance_id': r'USB\VID_17EF&PID_7E77&MI_01\7&2A3B4C&0&0001',
        'name': 'ADB Interface',
        'compatible_ids': [r'USB\Class_ff&SubClass_42&Prot_01'],
        'hardware_ids': [],
    }]
    devices = adb._classify_windows_pnp_devices(wpd, usb)
    assert len(devices) == 1
    assert devices[0]['serial'] == 'HA1ABCDE'
    assert devices[0]['label'] == 'Lenovo Legion Y700'
    short_label = adb._classify_windows_pnp_devices([
        {'instance_id': wpd[0]['instance_id'], 'name': 'Y700'}], usb)
    assert short_label[0]['label'] == 'Y700'
    assert devices[0]['has_mtp_interface'] is True
    assert devices[0]['has_adb_interface'] is True


@pytest.mark.skipif(sys.platform == 'win32', reason='Linux sysfs interface names contain ":" which is invalid on Windows')
def test_linux_sysfs_classifier_detects_y700_and_rejects_hid_mouse(tmp_path):
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    write(tmp_path / '1-2/idVendor', '17ef\n')
    write(tmp_path / '1-2/idProduct', '7e77\n')
    write(tmp_path / '1-2/serial', 'HA1ABCDE\n')
    write(tmp_path / '1-2/product', 'Legion Y700\n')
    write(tmp_path / '1-2/1-2:1.0/bInterfaceClass', '06\n')
    write(tmp_path / '1-2/1-2:1.0/bInterfaceSubClass', '01\n')
    write(tmp_path / '1-2/1-2:1.0/bInterfaceProtocol', '01\n')
    write(tmp_path / '1-2/1-2:1.0/interface', 'MTP\n')

    write(tmp_path / '1-3/idVendor', '17ef\n')
    write(tmp_path / '1-3/idProduct', '6009\n')
    write(tmp_path / '1-3/serial', 'M123\n')
    write(tmp_path / '1-3/product', 'Lenovo Mouse\n')
    write(tmp_path / '1-3/1-3:1.0/bInterfaceClass', '03\n')
    write(tmp_path / '1-3/1-3:1.0/bInterfaceSubClass', '01\n')
    write(tmp_path / '1-3/1-3:1.0/bInterfaceProtocol', '02\n')
    write(tmp_path / '1-3/1-3:1.0/interface', 'USB Mouse\n')

    write(tmp_path / 'usb1/idVendor', '17ef\n')
    write(tmp_path / 'usb1/idProduct', '1000\n')
    write(tmp_path / 'usb1/bDeviceClass', '09\n')
    write(tmp_path / 'usb1/serial', 'H123\n')
    write(tmp_path / 'usb1/product', 'Lenovo Hub\n')

    devices = adb._classify_linux_sysfs_devices(tmp_path)
    assert len(devices) == 1
    assert devices[0]['serial'] == 'HA1ABCDE'
    assert devices[0]['has_mtp_interface'] is True


def test_macos_usb_enumeration_failure_returns_empty(monkeypatch):
    monkeypatch.setattr(adb.sys, 'platform', 'darwin')
    def failing(*args, **kwargs):
        raise OSError('ioreg unavailable')
    monkeypatch.setattr(adb.subprocess, 'run', failing)
    assert adb.usb_android_devices() == []
