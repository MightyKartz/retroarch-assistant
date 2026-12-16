// Windows SDK bridge. Only the isolated MTP worker owns these COM objects.
// Callback strings are borrowed for the duration of the call.
#include <windows.h>
#include <PortableDeviceApi.h>
#include <PortableDevice.h>
#include <wrl/client.h>
#include <memory>
#include <string>
#include <vector>
#include <algorithm>

using Microsoft::WRL::ComPtr;
using Text = const wchar_t*;
using Row = void (*)(Text id, Text name, Text key, UINT64 size, int folder);
using Progress = int (*)(DWORD);
#define API extern "C" __declspec(dllexport) HRESULT
#define CHECK(expr) do { HRESULT checkedHr = (expr); if (FAILED(checkedHr)) return checkedHr; } while (0)

struct Device {
    ComPtr<IPortableDevice> device;
    ComPtr<IPortableDeviceContent> content;
    ComPtr<IPortableDeviceProperties> properties;
};

static HRESULT values(ComPtr<IPortableDeviceValues>& result) {
    return CoCreateInstance(CLSID_PortableDeviceValues, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&result));
}

static std::wstring stringValue(IPortableDeviceValues* props, REFPROPERTYKEY key) {
    PWSTR value = nullptr;
    if (FAILED(props->GetStringValue(key, &value)) || !value) return {};
    std::wstring result(value);
    CoTaskMemFree(value);
    return result;
}

static HRESULT properties(Device* d, Text id, std::initializer_list<PROPERTYKEY> keys,
                          ComPtr<IPortableDeviceValues>& result) {
    ComPtr<IPortableDeviceKeyCollection> list;
    CHECK(CoCreateInstance(CLSID_PortableDeviceKeyCollection, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&list)));
    for (const auto& key : keys) CHECK(list->Add(key));
    return d->properties->GetValues(id, list.Get(), &result);
}

API wpd_init() { return CoInitializeEx(nullptr, COINIT_MULTITHREADED); }
API wpd_list(Row emit) {
    ComPtr<IPortableDeviceManager> manager;
    CHECK(CoCreateInstance(CLSID_PortableDeviceManager, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&manager)));
    DWORD count = 0;
    CHECK(manager->GetDevices(nullptr, &count));
    if (!count) return S_OK;
    std::vector<PWSTR> ids(count);
    HRESULT hr = manager->GetDevices(ids.data(), &count);
    for (auto id : ids) {
        if (!id) continue;
        if (SUCCEEDED(hr)) {
            DWORD length = 0;
            manager->GetDeviceFriendlyName(id, nullptr, &length);
            std::vector<wchar_t> name(length + 1);
            if (length && FAILED(manager->GetDeviceFriendlyName(id, name.data(), &length))) name[0] = 0;
            emit(id, name.data(), L"", 0, 0);
        }
        CoTaskMemFree(id);
    }
    return hr;
}

API wpd_open(Text id, Device** result) {
    auto d = std::make_unique<Device>();
    ComPtr<IPortableDeviceValues> client;
    CHECK(values(client));
    CHECK(client->SetStringValue(WPD_CLIENT_NAME, L"RetroArch Assistant"));
    CHECK(CoCreateInstance(CLSID_PortableDeviceFTM, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&d->device)));
    CHECK(d->device->Open(id, client.Get()));
    CHECK(d->device->Content(&d->content));
    CHECK(d->content->Properties(&d->properties));
    *result = d.release();
    return S_OK;
}

API wpd_close(Device* d) { delete d; return S_OK; }

static HRESULT entry(Device* d, Text id, bool storage, Row emit) {
    ComPtr<IPortableDeviceValues> p;
    if (storage) {
        CHECK(properties(d, id, {WPD_FUNCTIONAL_OBJECT_CATEGORY, WPD_OBJECT_NAME,
            WPD_STORAGE_DESCRIPTION, WPD_OBJECT_PERSISTENT_UNIQUE_ID}, p));
        GUID category;
        if (FAILED(p->GetGuidValue(WPD_FUNCTIONAL_OBJECT_CATEGORY, &category)) ||
            category != WPD_FUNCTIONAL_CATEGORY_STORAGE) return S_OK;
        auto name = stringValue(p.Get(), WPD_STORAGE_DESCRIPTION);
        if (name.empty()) name = stringValue(p.Get(), WPD_OBJECT_NAME);
        emit(id, name.c_str(), stringValue(p.Get(), WPD_OBJECT_PERSISTENT_UNIQUE_ID).c_str(), 0, 1);
    } else {
        CHECK(properties(d, id, {WPD_OBJECT_CONTENT_TYPE, WPD_OBJECT_NAME,
            WPD_OBJECT_ORIGINAL_FILE_NAME, WPD_OBJECT_SIZE}, p));
        GUID type;
        CHECK(p->GetGuidValue(WPD_OBJECT_CONTENT_TYPE, &type));
        bool folder = type == WPD_CONTENT_TYPE_FOLDER;
        auto name = stringValue(p.Get(), WPD_OBJECT_ORIGINAL_FILE_NAME);
        if (name.empty()) name = stringValue(p.Get(), WPD_OBJECT_NAME);
        UINT64 size = 0;
        if (!folder) CHECK(p->GetUnsignedLargeIntegerValue(WPD_OBJECT_SIZE, &size));
        emit(id, name.c_str(), L"", size, folder);
    }
    return S_OK;
}

API wpd_children(Device* d, Text parent, Row emit) {
    ComPtr<IEnumPortableDeviceObjectIDs> items;
    CHECK(d->content->EnumObjects(0, parent ? parent : WPD_DEVICE_OBJECT_ID, nullptr, &items));
    for (;;) {
        PWSTR id = nullptr;
        ULONG fetched = 0;
        CHECK(items->Next(1, &id, &fetched));
        if (!fetched) return S_OK;
        HRESULT hr = entry(d, id, !parent, emit);
        CoTaskMemFree(id);
        CHECK(hr);
    }
}

API wpd_free(Device* d, Text storage, UINT64* size) {
    ComPtr<IPortableDeviceValues> p;
    CHECK(properties(d, storage, {WPD_STORAGE_FREE_SPACE_IN_BYTES}, p));
    return p->GetUnsignedLargeIntegerValue(WPD_STORAGE_FREE_SPACE_IN_BYTES, size);
}

API wpd_rename(Device* d, Text id, Text name) {
    ComPtr<IPortableDeviceValues> p, results;
    CHECK(values(p));
    CHECK(p->SetStringValue(WPD_OBJECT_ORIGINAL_FILE_NAME, name));
    HRESULT hr = d->properties->SetValues(id, p.Get(), &results);
    if (hr != S_FALSE) return hr;
    if (!results) return E_FAIL;
    HRESULT status = E_FAIL;
    CHECK(results->GetErrorValue(WPD_OBJECT_ORIGINAL_FILE_NAME, &status));
    return status;
}

API wpd_delete(Device* d, Text id) {
    ComPtr<IPortableDevicePropVariantCollection> ids, results;
    CHECK(CoCreateInstance(CLSID_PortableDevicePropVariantCollection, nullptr,
        CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&ids)));
    PROPVARIANT value{};
    value.vt = VT_LPWSTR;
    value.pwszVal = const_cast<PWSTR>(id); // Add copies the string
    CHECK(ids->Add(&value));
    HRESULT hr = d->content->Delete(PORTABLE_DEVICE_DELETE_NO_RECURSION, ids.Get(), &results);
    return hr == S_FALSE ? E_FAIL : hr;
}

static HRESULT creation(Text parent, Text name, bool folder, ComPtr<IPortableDeviceValues>& p) {
    CHECK(values(p));
    CHECK(p->SetStringValue(WPD_OBJECT_PARENT_ID, parent));
    CHECK(p->SetStringValue(WPD_OBJECT_NAME, name));
    CHECK(p->SetStringValue(WPD_OBJECT_ORIGINAL_FILE_NAME, name));
    CHECK(p->SetGuidValue(WPD_OBJECT_CONTENT_TYPE, folder ? WPD_CONTENT_TYPE_FOLDER : WPD_CONTENT_TYPE_GENERIC_FILE));
    return p->SetGuidValue(WPD_OBJECT_FORMAT, folder ? WPD_OBJECT_FORMAT_PROPERTIES_ONLY : WPD_OBJECT_FORMAT_UNSPECIFIED);
}

API wpd_mkdir(Device* d, Text parent, Text name, Row emit) {
    ComPtr<IPortableDeviceValues> p;
    CHECK(creation(parent, name, true, p));
    PWSTR id = nullptr;
    CHECK(d->content->CreateObjectWithPropertiesOnly(p.Get(), &id));
    emit(id, name, L"", 0, 1);
    CoTaskMemFree(id);
    return S_OK;
}

struct LocalFile {
    HANDLE handle;
    ~LocalFile() { if (handle != INVALID_HANDLE_VALUE) CloseHandle(handle); }
};

API wpd_download(Device* d, Text id, Text path, Progress progress) {
    ComPtr<IPortableDeviceResources> resources;
    ComPtr<IStream> stream;
    DWORD block = 0;
    CHECK(d->content->Transfer(&resources));
    CHECK(resources->GetStream(id, WPD_RESOURCE_DEFAULT, STGM_READ, &block, &stream));
    LocalFile file{CreateFileW(path, GENERIC_WRITE, 0, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr)};
    if (file.handle == INVALID_HANDLE_VALUE) return HRESULT_FROM_WIN32(GetLastError());
    std::vector<BYTE> buffer(std::clamp<DWORD>(block, 4096, 1024 * 1024));
    for (;;) {
        DWORD got = 0, written = 0;
        CHECK(stream->Read(buffer.data(), static_cast<DWORD>(buffer.size()), &got));
        if (!got) return S_OK;
        if (!WriteFile(file.handle, buffer.data(), got, &written, nullptr)) return HRESULT_FROM_WIN32(GetLastError());
        if (got != written) return STG_E_WRITEFAULT;
        if (progress(got)) return E_ABORT;
    }
}

API wpd_upload(Device* d, Text parent, Text name, Text path, Progress progress, Row emit) {
    LocalFile file{CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr)};
    if (file.handle == INVALID_HANDLE_VALUE) return HRESULT_FROM_WIN32(GetLastError());
    LARGE_INTEGER size;
    if (!GetFileSizeEx(file.handle, &size)) return HRESULT_FROM_WIN32(GetLastError());
    ComPtr<IPortableDeviceValues> p;
    CHECK(creation(parent, name, false, p));
    CHECK(p->SetUnsignedLargeIntegerValue(WPD_OBJECT_SIZE, size.QuadPart));
    ComPtr<IStream> stream;
    DWORD block = 0;
    CHECK(d->content->CreateObjectWithPropertiesAndData(p.Get(), &stream, &block, nullptr));
    std::vector<BYTE> buffer(std::clamp<DWORD>(block, 4096, 1024 * 1024));
    for (;;) {
        DWORD got = 0, written = 0;
        if (!ReadFile(file.handle, buffer.data(), static_cast<DWORD>(buffer.size()), &got, nullptr)) return HRESULT_FROM_WIN32(GetLastError());
        if (!got) break;
        CHECK(stream->Write(buffer.data(), got, &written));
        if (got != written) return STG_E_WRITEFAULT;
        if (progress(got)) return E_ABORT;
    }
    ComPtr<IPortableDeviceDataStream> data;
    CHECK(stream.As(&data));
    CHECK(stream->Commit(STGC_DEFAULT));
    PWSTR id = nullptr;
    CHECK(data->GetObjectID(&id));
    emit(id, name, L"", size.QuadPart, 0);
    CoTaskMemFree(id);
    return S_OK;
}
