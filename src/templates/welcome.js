/* Discovery updates the home screen only; opening a library is always explicit. */
const libraryHome = {generation: 0, loading: true, data: null, error: '', openError: '', opening: '', device: null, reconnecting: false};
let libraryDiscoveryRetry = null;
let homeUseAdb = false;
function windowsTransfer() {
    return libraryHome.data?.platform === 'win32' && homeMtpSupported() && !homeUseAdb;
}
function toggleHomeConnection() {
    if (workbench.operation || libraryHome.opening || libraryHome.reconnecting) return;
    homeUseAdb = !homeUseAdb;
    refreshLibrarySources();
}
const homeText = (zh, en) => workbenchText(zh, en);
/* Recovery steps escalate with the server-side failure history. Unlocking the
   screen cannot revive a wedged USB gadget, so that step is skipped for it. */
function homeMtpGuidance() {
    const level = libraryHome.data?.mtp?.level;
    return ({
        unlock: ['请解锁掌机并选择「文件传输」。', 'Unlock the handheld and select file transfer.'],
        replug: ['掌机的 USB 连接没有响应，请重新插拔数据线，或换一个 USB 接口。', 'The handheld is not responding over USB. Replug the cable or try another port.'],
        restart: ['掌机的 USB 连接已卡死，重新插拔也无效；请重启掌机后再试。', 'The handheld USB connection is wedged and replugging did not help. Restart the handheld.']
    })[level] || null;
}
function homeMtpSupported() {
    return libraryHome.data?.mtp_supported !== false;
}
function homeStatus(source) {
    if (source.status === 'usb_only' && source.hint === 'switch_ums') {
        return homeText(...(homeMtpSupported()
            ? ['检测到 Nintendo Switch：请在 Switch 打开 DBI（MTP 模式），或通过 Hekate UMS / 读卡器挂载 SD 卡后点击重新检测。', 'Nintendo Switch detected: open DBI (MTP mode) on Switch, or mount the SD card via Hekate UMS / card reader and refresh.']
            : ['检测到 Nintendo Switch：请通过 Hekate UMS（USB 磁盘模式）或读卡器挂载 SD 卡后点击重新检测。', 'Nintendo Switch detected: mount the SD card via Hekate UMS (USB Mass Storage) or a card reader and refresh.']));
    }
    if (source.device_kind === 'switch' && source.status === 'no_library') {
        return homeText('已识别 Switch 大气层目录，暂无 .lpl 游戏列表，可进入后自动扫描', 'Switch Atmosphere directory found; no .lpl playlists yet — enter to auto-scan');
    }
    if (windowsTransfer() && source.status === 'unauthorized') {
        return homeText('可下滑点开 USB 通知，选择「文件传输」。若要使用调试连接，请在掌机上确认信任这台电脑。',
            'Swipe down, tap the USB notification and select File transfer. For debugging, confirm the trust prompt on your handheld.');
    }
    if (windowsTransfer() && ['usb_only', 'offline'].includes(source.status)) {
        return homeText('请解锁掌机，从屏幕顶部下滑，点开 USB 通知，选择「文件传输」。助手会自动检测。',
            'Unlock the handheld, swipe down, tap the USB notification and choose File transfer. Detection is automatic.');
    }
    if (source.status === 'usb_only' && (!homeMtpSupported() || homeUseAdb)) {
        return homeText(...(source.hint === 'adb_driver'
            ? ['检测到 USB 调试接口，但系统尚未识别 ADB；请安装厂商或通用 Android ADB 驱动后重新检测。', 'USB debugging interface detected, but ADB is not recognized yet. Install the vendor or generic Android ADB driver and refresh.']
            : ['已通过 USB 连接，当前系统需使用 ADB：请在设备上开启「USB 调试」并授权此电脑。', 'Connected via USB. This platform requires ADB: enable USB debugging on the device and authorize this computer.']));
    }
    const labels = {
        usb_only: source.error
            ? (homeMtpGuidance() || ['USB 已连接，掌机存储暂不可用；请解锁掌机，稍后自动重试。', 'USB is connected, but storage is unavailable. Unlock the handheld; detection will retry automatically.'])
            : ['解锁掌机并选择 USB 文件传输。', 'Unlock the handheld and select USB file transfer.'],
        ready: ['已识别游戏库', 'Game library found'],
        unauthorized: ['等待设备授权 · 请在设备上允许 USB 调试', 'Authorization required · Allow USB debugging on the device'],
        offline: ['设备离线 · 请重新连接 USB', 'Device offline · Reconnect USB'],
        disconnected: ['设备未连接', 'Device disconnected'],
        missing: ['目录不存在或磁盘未挂载', 'Folder missing or drive not mounted'],
        no_permissions: ['ADB 权限不足 · 请配置 USB 设备权限后重新连接', 'Insufficient ADB permissions · Configure USB device permissions and reconnect'],
        no_library: source.transport === 'mtp'
            ? ['存储可读取，未找到游戏库', 'Storage is readable; no game library found']
            : ['设备已连接，未找到游戏库', 'Device connected; no game library found']
    };
    return homeText(...(labels[source.status] || ['无法读取', 'Unavailable']));
}
function homeReconnectAction(busy) {
    const actions = document.createElement('div');
    actions.className = 'home-source-actions';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-muted';
    button.disabled = busy || libraryHome.reconnecting;
    if (typeof wbIcon === 'function') button.append(wbIcon('refresh'));
    const label = document.createElement('span');
    label.textContent = libraryHome.reconnecting ? homeText('正在重新连接…', 'Reconnecting…') : homeText('重新连接', 'Reconnect');
    button.append(label);
    button.onclick = () => reconnectDevice();
    actions.append(button);
    return actions;
}
async function reconnectDevice() {
    if (workbench.operation || libraryHome.reconnecting) return;
    libraryHome.reconnecting = true; libraryHome.openError = '';
    renderLibraryHome();
    try {
        await desktopRequest('/api/device/reconnect', {});
    } catch (error) {
        libraryHome.openError = error.message;
    } finally {
        libraryHome.reconnecting = false;
        await refreshLibrarySources();
    }
}
async function detectHomeHandheld() {
    await refreshLibrarySources();
    document.getElementById('scan-default-btn').focus();
    document.getElementById('home-devices').scrollIntoView({block: 'nearest'});
}
function renderLibraryHome() {
    const panel = document.getElementById('library-onboarding');
    if (!panel) return;
    const busy = Boolean(workbench.operation);
    const text = (id, zh, en) => { document.getElementById(id).textContent = homeText(zh, en); };
    text('home-title', '打开游戏库', 'Open library');
    text('home-pc-title', 'PC 版 RetroArch', 'RetroArch on PC');
    text('home-pc-note', '选择整合包或 RetroArch 文件夹', 'Choose your pack or RetroArch folder');
    text('home-usb-title', 'USB 连接掌机', 'USB handheld');
    text('home-usb-note', '连接数据线，检测掌机游戏库', 'Connect a data cable and detect devices');
    text('home-sd-title', 'SD 卡 / 移动硬盘', 'SD card / USB drive');
    text('home-sd-note', '选择卡内的 RetroArch 文件夹', 'Choose RetroArch on your drive');
    for (const id of ['home-pc', 'home-usb', 'home-sd']) {
        document.getElementById(id).disabled = busy || Boolean(libraryHome.opening) || (id === 'home-usb' && libraryHome.loading);
    }
    text('home-back', '切换设备', 'Switch device');
    text('home-description', '通过 USB 连接掌机，读取并管理掌机上的游戏库。', 'Connect your handheld via USB to read and manage its game library.');
    text('home-devices-title', '掌机连接状态', 'Handheld connection');
    const mode = document.getElementById('home-connection-mode');
    if (mode) {
        mode.hidden = libraryHome.data?.platform !== 'win32' || !homeMtpSupported();
        mode.disabled = busy || libraryHome.reconnecting || Boolean(libraryHome.opening);
        mode.textContent = homeUseAdb ? homeText('返回文件传输', 'Back to file transfer') : homeText('改用 USB 调试（备用）', 'Use USB debugging instead');
    }
    if (homeUseAdb) {
        text('home-description', '在掌机的「设置 → 关于设备」连续点按「版本号」7 次，再到「系统 → 开发者选项」开启「USB 调试」。仅在信任这台电脑时点「允许」。',
            'On the handheld, tap Build number seven times in Settings → About device. In System → Developer options, enable USB debugging. Tap Allow only if you trust this computer.');
    } else if (windowsTransfer()) {
        text('home-description', '用 USB 数据线连接掌机，助手会自动检测。无需开启开发者选项。',
            'Connect the handheld with a USB data cable for automatic detection. Developer options are not required.');
    }
    const refresh = document.getElementById('scan-default-btn');
    refresh.title = libraryHome.loading ? homeText('检测中…', 'Detecting…') : homeText('重新检测', 'Refresh devices');
    refresh.setAttribute('aria-label', refresh.title);
    refresh.disabled = busy || libraryHome.loading;
    panel.setAttribute('aria-busy', String(libraryHome.loading || Boolean(libraryHome.opening)));
    const message = document.getElementById('home-message');
    message.textContent = libraryHome.openError || libraryHome.error;
    message.hidden = !message.textContent;
    const connected = homeDeviceSources(libraryHome.data?.sources || []);
    const renderSourceRow = source => {
        const row = document.createElement('div');
        row.className = 'home-source';
        row.dataset.status = source.status;
        row.dataset.tone = libraryHome.loading ? 'muted' : source.status === 'ready' ? 'ready'
            : (['usb_only', 'unauthorized', 'no_permissions'].includes(source.status)) ? 'warn' : 'muted';
        if (source.status === 'usb_only' && source.error) row.dataset.retrying = 'true';
        const icon = document.createElement('span');
        icon.className = 'home-source-icon';
        icon.setAttribute('aria-hidden', 'true');
        if (typeof wbIcon === 'function') icon.append(wbIcon(source.transport !== 'local' || source.device_kind === 'switch' ? 'device-gamepad' : 'folder'));
        else icon.textContent = source.transport !== 'local' || source.device_kind === 'switch' ? 'USB' : homeText('目录', 'DIR');
        const body = document.createElement('div'); body.className = 'home-source-body';
        const title = document.createElement('strong'); title.textContent = source.label;
        const path = document.createElement('p'); path.className = 'home-source-path';
        path.textContent = source.transport !== 'local' ? decodeURIComponent(source.path.replace(/^mtp:\/\/[^/]+\/[^/]+|^adb:\/\/[^/]+/, '')) || homeText('设备存储', 'Device storage') : source.path;
        if (source.storages) path.textContent = homeText(`${source.storages.length} 个存储空间`, `${source.storages.length} storage locations`);
        if (source.transport === 'local') path.title = source.path;
        const state = document.createElement('p'); state.className = 'home-source-state';
        state.textContent = libraryHome.loading ? homeText('正在重新检测连接…', 'Checking the connection…') : homeStatus(source);
        body.append(title);
        const canOpen = ['ready', 'no_library'].includes(source.status);
        if (canOpen) body.append(path);
        body.append(state);
        row.append(icon, body);
        if (!canOpen) {
            if (source.status === 'usb_only' && source.error) row.append(homeReconnectAction(busy));
            return row;
        }
        const actions = document.createElement('div');
        actions.className = 'home-source-actions';
        const button = document.createElement('button'); button.type = 'button';
        button.className = 'btn' + (source.status !== 'ready' ? ' btn-muted' : '');
        button.textContent = libraryHome.opening && libraryHome.opening === source.path ? homeText('正在打开…', 'Opening…')
            : source.status === 'no_library' && !(source.transport === 'local' && source.device_kind === 'switch') ? homeText('选择掌机中的游戏目录', 'Choose a folder on handheld')
            : homeText('进入游戏库', 'Enter game library');
        button.setAttribute('aria-label', button.textContent + ' · ' + source.label);
        button.disabled = busy || libraryHome.loading;
        button.onclick = () => source.status === 'no_library' && !(source.transport === 'local' && source.device_kind === 'switch') ? openHandheldDirectory(source) : openLibrarySource(source);
        actions.append(button);
        row.append(actions);
        return row;
    };

    const devicesEl = document.getElementById('home-devices');
    devicesEl.replaceChildren();
    if (!connected.length) {
        if (!libraryHome.loading) {
            const guide = document.createElement('div');
            guide.className = libraryHome.error ? 'home-empty home-empty-error' : 'home-empty-guide';
            const heading = document.createElement('p');
            heading.className = 'home-empty-title';
            heading.textContent = libraryHome.error
                ? homeText('未能完成设备检测，请检查连接后重新检测。', 'Could not detect devices. Check the connection and retry.')
                : homeText('等待连接掌机', 'Waiting for handheld');
            guide.append(heading);
            if (!libraryHome.error) {
                const desc = document.createElement('p');
                desc.className = 'home-empty-desc';
                if (windowsTransfer()) {
                    desc.textContent = homeText('解锁掌机，从屏幕顶部下滑，点开 USB 通知，选择「文件传输」。没有 USB 通知？请换一根能传输数据的线或换个 USB 接口。',
                        'Unlock the handheld, swipe down, tap the USB notification and select File transfer. No notification? Try a data cable or a different USB port.');
                } else if (homeUseAdb) {
                    desc.textContent = homeText('等待 USB 调试连接。请在掌机上确认弹窗，如未出现，请检查 USB 调试开关和电脑上的设备驱动。',
                        'Waiting for USB debugging. Confirm the prompt on the handheld. If none appears, check USB debugging and the device driver.');
                } else if (!homeMtpSupported()) {
                    desc.textContent = libraryHome.data?.platform === 'win32'
                        ? homeText('使用 USB 数据线连接掌机或安卓平板，在「开发者选项」中开启「USB 调试」并授权此电脑，然后点击「重新检测」。若仍未识别，请安装厂商或通用 Android ADB 驱动。', 'Connect your handheld or Android tablet via USB, enable USB debugging in Developer Options and authorize this computer, then refresh. If it is still not detected, install the vendor or generic Android ADB driver.')
                        : homeText('使用 USB 数据线连接掌机或安卓平板，开启「USB 调试」并授权此电脑，然后点击「重新检测」。', 'Connect your handheld or Android tablet via USB, enable USB debugging and authorize this computer, then refresh.');
                } else {
                    desc.textContent = homeText('使用 USB 数据线连接掌机，解锁屏幕并选择「文件传输」，然后点击「重新检测」。', 'Connect the handheld with a USB data cable, unlock it and select file transfer, then refresh detection.');
                }
                guide.append(desc);
            }
            const actions = document.createElement('div');
            actions.className = 'home-empty-actions';
            const retry = document.createElement('button');
            retry.type = 'button'; retry.className = 'btn btn-muted'; retry.disabled = busy;
            if (typeof wbIcon === 'function') retry.append(wbIcon('refresh'));
            const label = document.createElement('span'); label.textContent = homeText('重新检测', 'Refresh devices');
            retry.append(label); retry.onclick = () => refreshLibrarySources();
            actions.append(retry);
            guide.append(actions);
            devicesEl.append(guide);
        } else {
            const empty = document.createElement('p');
            empty.className = 'home-empty';
            empty.textContent = homeText('正在检测掌机连接…', 'Checking handheld connections…');
            devicesEl.append(empty);
        }
    } else {
        for (const source of connected) devicesEl.append(renderSourceRow(source));
    }

}
function scheduleHomeDiscovery() {
    clearTimeout(libraryDiscoveryRetry);
    const data = libraryHome.data;
    const windows = data?.platform === 'win32';
    const visible = homeDeviceSources(data?.sources || []);
    if (!windows && !data?.sources.some(source => source.status === 'usb_only' && source.error)
        && !visible.some(source => source.status === 'unauthorized')) return;
    libraryDiscoveryRetry = setTimeout(() => {
        if (document.getElementById('library-onboarding').hidden) return;
        if (workbench.operation || libraryHome.opening || libraryHome.reconnecting || document.hidden
            || document.querySelector?.('dialog[open]')) {
            scheduleHomeDiscovery();
            return;
        }
        refreshLibrarySources(true);
    }, windows ? 3000 : 5000);
}

async function refreshLibrarySources(quiet = false) {
    if (workbench.operation) return;
    clearTimeout(libraryDiscoveryRetry);
    const generation = ++libraryHome.generation;
    const previous = libraryHome.data;
    if (!quiet) {
        libraryHome.loading = true; libraryHome.error = ''; libraryHome.openError = '';
        renderLibraryHome();
    }
    let changed = !quiet;
    try {
        const query = [];
        if (homeUseAdb) query.push('mode=adb');
        if (quiet && previous?.usb_token && previous.sources.some(s => s.transport === 'mtp' && s.status === 'ready')) {
            query.push('watch=' + encodeURIComponent(previous.usb_token));
        }
        const data = await desktopRequest('/api/library/sources' + (query.length ? '?' + query.join('&') : ''));
        if (generation !== libraryHome.generation || data.unchanged) return;
        changed = changed || libraryHome.error || previous.mtp?.level !== data.mtp?.level
            || JSON.stringify(previous.sources) !== JSON.stringify(data.sources);
        libraryHome.data = data;
        libraryHome.error = '';
    } catch (error) {
        if (generation === libraryHome.generation) {
            changed = true;
            libraryHome.data = previous?.platform === 'win32' ? {...previous, sources: []} : null;
            libraryHome.error = error.message;
        }
    } finally {
        if (generation === libraryHome.generation) {
            libraryHome.loading = false;
            if (changed) renderLibraryHome();
            scheduleHomeDiscovery();
        }
    }
}
window.addEventListener('focus', () => {
    if (!document.getElementById('library-onboarding').hidden && !desktopDialog.open
        && !libraryHome.loading && !libraryHome.opening) refreshLibrarySources();
});
async function openLibrarySource(source) {
    if (workbench.operation || libraryHome.loading) return;
    closeGameFiles();
    ++libraryHome.generation;
    clearTimeout(libraryDiscoveryRetry);
    libraryHome.device = source.storages ? source : null;
    libraryHome.opening = source.path; libraryHome.openError = '';
    document.getElementById('retroarch_root').value = source.path;
    try { await scanDevice(false); }
    finally { libraryHome.opening = ''; renderLibraryHome(); scheduleHomeDiscovery(); }
}
function handheldStorageRoot(path) {
    const mtp = String(path).match(/^(mtp:\/\/[^/]+\/[^/]+)/);
    if (mtp) return mtp[1] + '/';
    const adb = String(path).match(/^(adb:\/\/[^/]+)/);
    return adb ? adb[1] + '/storage' : '';
}
function openHandheldDirectory(source) {
    if (workbench.operation || libraryHome.loading) return;
    const root = handheldStorageRoot(source.path);
    if (!root) return;
    libraryHome.device = source.storages ? source : null;
    builtInFilePicker('retroarch_root', true, document.activeElement,
        {root, initial: root, storages: source.storages || []});
}
function changeHandheldPickerStorage(root) {
    filePickerRoot = root;
    loadFileList(root);
}
function showLibraryHome() {
    if (workbench.operation) return;
    closeGameFiles();
    if (typeof invalidateGameLibraryCache === 'function') invalidateGameLibraryCache();
    overviewReturn = null;
    libraryHome.device = null;
    currentDeviceScan = null;
    renderDeviceScan(null);
    for (const id of ['playlist_path', 'system_name']) document.getElementById(id).value = '';
    invalidateWorkbenchPreview();
    refreshLibrarySources();
}


function homeSourceSerial(source) {
    if (!source) return '';
    if (source.serial) return String(source.serial).trim().toLowerCase();
    const path = String(source.path || '');
    const mtpMatch = path.match(/^mtp:\/\/([^/]+)/);
    if (mtpMatch) return decodeURIComponent(mtpMatch[1]).trim().toLowerCase();
    const adbMatch = path.match(/^adb:\/\/([^/]+)/);
    return adbMatch ? decodeURIComponent(adbMatch[1]).trim().toLowerCase() : '';
}

function homeSourceLabelKey(source) {
    return String(source?.device_name || source?.label || '').trim().toLowerCase();
}

function homeDeviceSources(sources) {
    const devices = [], grouped = new Map(), byUsbSerial = new Map();
    const adbDeviceSerials = new Set(sources
        .filter(source => source.transport === 'adb' && source.status !== 'usb_only')
        .map(source => homeSourceSerial(source)).filter(Boolean));
    for (const source of sources) {
        if (source.transport !== 'mtp') continue;
        const key = homeSourceSerial(source);
        let device = grouped.get(key);
        if (!device) {
            device = {...source, serial: key, label: source.device_name || homeText('Android USB 设备', 'Android USB device'), storages: []};
            grouped.set(key, device); devices.push(device);
        }
        const usbSerial = String(source.usb_serial || '').trim().toLowerCase();
        if (usbSerial) byUsbSerial.set(usbSerial, device);
        device.storages.push(source);
        if (source.status === 'ready' && device.status !== 'ready') {
            device.path = source.path; device.status = source.status;
        }
    }
    const labelCounts = new Map();
    const byUniqueLabel = new Map();
    for (const device of grouped.values()) {
        if (!['ready', 'no_library'].includes(device.status)) continue;
        const labelKey = homeSourceLabelKey(device);
        if (!labelKey) continue;
        labelCounts.set(labelKey, (labelCounts.get(labelKey) || 0) + 1);
        byUniqueLabel.set(labelKey, device);
    }
    for (const [labelKey, count] of labelCounts) {
        if (count > 1) byUniqueLabel.delete(labelKey);
    }
    const mountedSwitch = sources.some(source => source.device_kind === 'switch' && ['ready', 'no_library'].includes(source.status));
    for (const source of sources) {
        if (source.transport !== 'adb') continue;
        if (mountedSwitch && source.device_kind === 'switch' && source.status === 'usb_only') continue;
        const key = homeSourceSerial(source);
        if (source.status === 'usb_only' && key && adbDeviceSerials.has(key)) continue;
        const mtpDevice = (key && (grouped.get(key) || byUsbSerial.get(key)))
            || byUniqueLabel.get(homeSourceLabelKey(source)) || null;
        if (mtpDevice && ['ready', 'no_library'].includes(mtpDevice.status)) {
            if (source.status === 'ready' && !mtpDevice.alternate) mtpDevice.alternate = source;
            continue;
        }
        devices.push(source);
    }
    for (const source of sources) {
        if (source.transport === 'local' && source.device_kind === 'switch') devices.push(source);
    }
    return devices;
}

function renderDeviceStorage() {
    const field = document.getElementById('device-storage-field');
    const select = document.getElementById('device-storage-select');
    const storages = libraryHome.device?.storages || [];
    field.hidden = storages.length < 2;
    select.disabled = Boolean(workbench.operation);
    if (field.hidden) return;
    const root = document.getElementById('retroarch_root').value;
    select.replaceChildren(...storages.map(source => new Option(source.label, source.path)));
    select.value = root;
}

async function selectDeviceStorage() {
    if (workbench.operation) return;
    document.getElementById('retroarch_root').value = document.getElementById('device-storage-select').value;
    await scanDevice();
}
