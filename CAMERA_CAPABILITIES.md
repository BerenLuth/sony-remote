# Sony a6000 over Wi‑Fi and USB: observed capabilities

What the camera actually exposes over Wi‑Fi and USB, mode by mode, as probed from Linux.
Everything here was tested against the real camera. Nothing is taken from documentation.

| | |
|---|---|
| Camera | Sony ILCE‑6000 (a6000), firmware v3.21 (from photo EXIF) |
| Camera network | `DIRECT-CXE0:ILCE-6000`, WPA2 |
| Observed on | 2026‑12‑09 |

The camera offers different services depending on the mode chosen on the camera.
**Switching between modes is only possible on the camera:** neither mode offers a way to do it over Wi‑Fi.

---

## Gallery mode: Send to Smartphone > Select on Smartphone

### Network

| | |
|---|---|
| Camera address | `10.0.0.1` |
| Address given to the PC | `10.0.1.1/16` (DHCP, gateway `10.0.0.1`) |
| Open TCP ports | **64321** (UPnP description and control), **60151** (file downloads) |
| Everything else | closed (full scan of ports 1 to 65535) |

The camera works as a standard **UPnP/DLNA media server** (`urn:schemas-upnp-org:device:MediaServer:1`,
`Server: UPnP/1.0 SonyImagingDevice/1.0`). Device description: `http://10.0.0.1:64321/DmsRmtDesc.xml`.

The description also advertises a Camera Remote API (`camera`, `guide` and `system` services at
`http://10.0.0.1:10000/sony`) and a live view at `http://10.0.0.1:60152/liveview.JPG`.
**Neither is reachable in this mode:** ports 10000 and 60152 refuse connections.

### What you can do

| Function | Works | Notes |
|---|---|---|
| List shooting days | ✅ | One folder per day: 65 days on the current card |
| List the photos of a day | ✅ | Pages of at most 50 entries |
| Read photo metadata | ✅ | File name, date and time taken, file size, resolution |
| Download thumbnail | ✅ | 160×120, about 13 KB |
| Download small preview | ✅ | 640×428, about 45 KB |
| Download large preview | ✅ | 1616×1080 (about 2 MP), about 300 KB |
| Download the original JPEG | ✅ | 6000×4000, about 5 MB, byte‑identical to the card |
| Sort photos by date | ✅ | `SortCriteria` `+dc:date` / `-dc:date` |
| Read a single item's metadata | ✅ | `Browse` with `BrowseMetadata` |
| Whole card visible | ✅ | All 2,504 photos, not only a selection made on the camera |

### What you cannot do

| Function | Result |
|---|---|
| Download RAW (`.ARW`) files | ❌ Not listed. Requesting an `.ARW` URL returns **404** |
| Download videos | ❌ None listed. The server announces JPEG formats only |
| Resume an interrupted download | ❌ HTTP range requests are refused with **406** |
| Search | ❌ `Search` answers but ignores its criteria and always returns the top folder. Type filters fail |
| Browse other than by date | ❌ The only view is `Date` |
| Delete, rename, protect or upload files | ❌ No such actions. Every object is `restricted="1"` (read only) |
| Shoot, live view, change settings | ❌ No control API in this mode |
| Switch the camera to remote mode | ❌ No API is available to do it. It has to be done on the camera |

### Technical reference

#### UPnP services and actions

ContentDirectory (`/upnp/control/ContentDirectory`):

| Action | Observed result |
|---|---|
| `Browse` | Works. `BrowseDirectChildren` and `BrowseMetadata` |
| `GetSortCapabilities` | `dc:date` |
| `GetSearchCapabilities` | `@id` |
| `GetSystemUpdateID` | A number (`1067013670`), constant during the session |
| `Search` | Not in the service description. Answers, but is unusable (see above) |

ConnectionManager (`/upnp/control/ConnectionManager`):

| Action | Observed result |
|---|---|
| `GetProtocolInfo` | Source: JPEG_TN, JPEG_SM, JPEG_LRG and `image/jpeg:*` only. Sink: empty |
| `GetCurrentConnectionIDs` | `0` |
| `GetCurrentConnectionInfo` | Listed. Not useful here |

#### Folder structure

```
0                                         root
└── PhotoRoot                             mediaClass P,V
    └── Date  (02_00_…)                   containerClass photoAllDateTime:1, 65 children
        ├── 2023-12-16  (03_01_…_000001…) 16 photos
        ├── …                             titles look like 2024-3-9 (no zero padding)
        └── 2026-12-9   (03_01_…_000065…) 4 photos
            └── DSC09761.JPG  (04_02_…)   object.item.imageItem.photo
```

#### Image versions of each photo

Every photo has four `res` entries. All of them are downloaded with a plain HTTP GET from port 60151:

| Version | URL starts with | Size | DLNA profile |
|---|---|---|---|
| Thumbnail | `TN_DSC…JPG` | 160×120 | `JPEG_TN` |
| Small | `SM_DSC…JPG` | 640×428 | `JPEG_SM` |
| Large | `LRG_DSC…JPG` | 1616×1080 | `JPEG_LRG` |
| Original | `ORG_DSC…JPG` | 6000×4000 | none. Carries `size` and `resolution` attributes |

The URL must include the query string from the listing. The same path without it returns 404.

#### Limits and performance

| | |
|---|---|
| Entries per Browse response | 50 maximum, even when more are requested |
| Listing all 65 days | about 1.4 s |
| Listing every photo on the card | about 75 s for 1,583 photos |
| Thumbnail download | about 0.13 s |
| Original download speed | about 3.5 MB/s (29 Mbit/s): about 1.5 s per photo |
| Download responses | `Content-Length` sent, `Cache-Control: no-cache`, `transferMode.dlna.org: Interactive` |

---

## Remote mode: Smart Remote Embedded

Observed with the mode dial on **Intelligent Auto** and a lens without power zoom.

### Network

| | |
|---|---|
| Camera address | `192.168.122.1` |
| Address given to the PC | `192.168.122.x/24` (DHCP, gateway `192.168.122.1`) |
| Open TCP ports | **8080** (Camera Remote API and live view), **61000** (internal UPnP server: answers 404 to everything) |
| Everything else | closed (full scan of ports 1 to 65535). Port 64321 from gallery mode is gone |

The camera speaks Sony's **Camera Remote API**: JSON‑RPC over HTTP POST.

| | |
|---|---|
| Endpoint | `http://192.168.122.1:8080/sony/camera` (also `/sony/guide`, `/sony/accessControl`) |
| In‑camera app | `Smart Remote Control SR/2.11`, API level `2.0.0` (from `getApplicationInfo`) |
| API version | `1.0` only. Version `1.1` is refused (error 14) |
| Session start | `startRecMode`. The full method list appears about 3 s later |

### What you can do

| Function | Works | Method | Notes |
|---|---|---|---|
| Live view | ✅ | `startLiveview` / `stopLiveview` | 640×424 JPEG frames, about **16.6 fps**, about 29 KB per frame (3.9 Mbit/s), no frame drops |
| Take a photo | ✅ | `actTakePicture` | About 1.7 s per shot. Saved to the card. Returns a postview URL |
| Postview (preview of the shot) | ✅ | | 1616×1080 JPEG (`2M`) with full EXIF |
| Self‑timer | ✅ | `setSelfTimer` / `getSelfTimer` | **0 or 2 s only** |
| Zoom | ✅ (no effect) | `actZoom` | Accepted (`in` / `out`, `start` / `stop` / `1shot`). Moves only a power‑zoom lens. With this lens the zoom position stays 0 |
| Shoot mode | ✅ | `setShootMode` / `getShootMode` | **`still` only** |
| Camera state updates | ✅ | `getEvent` | `false` returns immediately. `true` waits until something changes (about 15 s at most) |
| Read exposure values | ✅ (through events) | `getEvent` | Mode, aperture, shutter speed, ISO, white balance, exposure compensation, flash mode, program shift |

Values reported by `getEvent` during the test:

| Event | Example value | Changeable over Wi‑Fi |
|---|---|---|
| `cameraStatus` | `IDLE` | |
| `exposureMode` | `Intelligent Auto` (no other choices offered) | ❌ |
| `fNumber` | `4.0` | ❌ |
| `shutterSpeed` | `1/60` | ❌ |
| `isoSpeedRate` | `AUTO` | ❌ |
| `whiteBalance` | `Auto WB` | ❌ |
| `exposureCompensation` | 0, range 0 to 0 in Intelligent Auto | ❌ |
| `flashMode` | `on` | ❌ |
| `selfTimer` | 0, choices 0 and 2 | ✅ |
| `shootMode` | `still`, the only choice | ✅ (still only) |
| `postviewImageSize` | `2M`, choices `Original` and `2M` | ❌ (Not Available Now) |
| `zoomInformation` | position 0, 1 zoom box | |
| `liveviewStatus` | `true` while streaming | |
| `programShift` | not shifted | ❌ |
| `touchAFPosition` | not set | ❌ |

The event feed contains no battery level, storage information or remaining‑shots count.

### What you cannot do

| Function | Result |
|---|---|
| Record video | ❌ `setShootMode ["movie"]` fails with **HTTP 500**. Only `still` is offered |
| Set aperture, shutter speed, ISO, white balance, exposure mode, exposure compensation, flash, program shift | ❌ **HTTP 403 Forbidden** (see "Locked methods" below) |
| Read those values with their own get methods | ❌ HTTP 403. `getExposureCompensation` returns 403 even though the camera lists it as available. The values do arrive through `getEvent` |
| Touch to focus | ❌ `setTouchAFPosition` / `cancelTouchAFPosition`: HTTP 403 |
| Larger live view | ❌ `startLiveviewWithSize`, `getLiveviewSize`: HTTP 403 |
| Original‑size postview | ❌ `setPostviewImageSize`: Not Available Now |
| Switch to gallery mode | ❌ `setCameraFunction` does not exist (error 12, No such method). It is not in `getMethodTypes` either |
| Browse or download photos | ❌ No `avContent` service in this mode. Use gallery mode |
| Self‑timer of 10 s, burst, bracketing, interval shooting | ❌ Not offered |

### Locked methods

`getMethodTypes` shows the app *supports* many more methods than it allows. Calling them gives **HTTP 403 Forbidden**:

`getExposureMode`, `setExposureMode`, `getFNumber`, `setFNumber`, `getShutterSpeed`, `setShutterSpeed`,
`getIsoSpeedRate`, `setIsoSpeedRate`, `getWhiteBalance`, `setWhiteBalance`, `getExposureCompensation`,
`setExposureCompensation`, `getFlashMode`, `setFlashMode`, `setProgramShift`, `getSupportedProgramShift`,
`setTouchAFPosition`, `getTouchAFPosition`, `cancelTouchAFPosition`, `getLiveviewSize`, `startLiveviewWithSize`
(and the `getAvailable…` / `getSupported…` forms of each).

The `accessControl` service offers `actEnableMethods`, a signed handshake (developer name, developer ID and signature)
that enables restricted methods for a session. **It was not tried here**, so whether it would unlock these
methods on this camera is not known. Whether they would also need a different dial position (P, A, S or M
instead of Intelligent Auto) is not known either.

### Technical reference

#### Services

| Service | Methods (from `getMethodTypes`) |
|---|---|
| `camera` | 61 methods: the ones listed in this section plus their get, getAvailable and getSupported forms |
| `guide` | `getServiceProtocols`, `getMethodTypes`, `getVersions`. Reports `accessControl`, `camera` and `guide`, all `xhrpost:jsonizer` |
| `accessControl` | `actEnableMethods`, `getMethodTypes`, `getVersions` |
| `system`, `avContent` | not present (no answer) |

#### Methods available after `startRecMode` (from `getAvailableApiList`)

`getVersions`, `getMethodTypes`, `getApplicationInfo`, `getAvailableApiList`, `getEvent`, `actTakePicture`,
`stopRecMode`, `startLiveview`, `stopLiveview`, `actZoom`, `setSelfTimer`, `getSelfTimer`, `getAvailableSelfTimer`,
`getSupportedSelfTimer`, `getExposureCompensation`, `getAvailableExposureCompensation`,
`getSupportedExposureCompensation`, `setShootMode`, `getShootMode`, `getAvailableShootMode`,
`getSupportedShootMode`, `getSupportedFlashMode`

Before `startRecMode` only `getVersions`, `getMethodTypes`, `getApplicationInfo`, `getAvailableApiList`,
`getEvent`, `startRecMode` and `stopRecMode` are available.

#### Live view stream

`startLiveview` returns `http://192.168.122.1:8080/liveview/liveviewstream`, an endless HTTP response made of packets:

| Part | Size | Content |
|---|---|---|
| Common header | 8 bytes | `0xFF`, payload type (`0x01` = JPEG), sequence number (2 bytes), timestamp (4 bytes) |
| Payload header | 128 bytes | start code `24 35 68 79`, JPEG size (3 bytes), padding size (1 byte), reserved |
| JPEG | as given | one 640×424 frame |
| Padding | as given | |

#### Errors seen

| Error | Meaning |
|---|---|
| HTTP 403 | Method locked (see above) |
| HTTP 500 | `setShootMode ["movie"]` |
| `[1, "Not Available Now"]` | Method exists but not in the current state (e.g. `awaitTakePicture` with nothing pending) |
| `[12, "<method>"]` | No such method |
| `[14, "1.1"]` | Unsupported API version |

#### Not tested

`stopRecMode` (would end the remote session).

---

## USB: PC Remote

Camera menu: **USB Connection > PC Remote**, camera connected to the PC by USB.
Observed with the mode dial on **Intelligent Auto** and quality set to **RAW+JPEG**.
Tested with a minimal PTP client in Python on top of the system `libusb` (no gphoto2 installed).

### Connection

| | |
|---|---|
| USB ID | `054c:094e` (Sony, `ILCE-6000`), USB 2.0 High Speed (480 Mbit/s) |
| Interface | class 06 (Still Image / **PTP**), no kernel driver needed |
| Endpoints | bulk out `0x02`, bulk in `0x81`, interrupt in `0x83` (events) |
| Access | the logged‑in user has read‑write access to the device (no root needed) |
| Protocol | PTP 1.00 with "Sony PTP Extensions" (vendor ID `0x11`), Sony extension version 200 |
| Device version | `3.0` |
| Session start | `OpenSession`, then Sony `SDIO_Connect` phases 1 and 2, `SDIO_GetExtDeviceInfo`, `SDIO_Connect` phase 3 |

Setting values read right after connecting can be incomplete (zeros). They fill in after a few seconds.

### What you can do

| Function | Works | Notes |
|---|---|---|
| Take a photo from the PC | ✅ | Half press, full press, release (controls `0xD2C1` and `0xD2C2`) |
| Change settings | ✅ | `SDIO_SetExtDevicePropValue` (`0x9205`). Tested: aspect ratio and image size. The new value shows up after about 0.5 to 1 s |
| Receive the photo on the PC | ✅ | The camera announces it (`0xD215` gets bit `0x8000`), then it is fetched as object `0xFFFFC001` |
| **RAW files** | ✅ | With RAW+JPEG both arrive, one after the other: `DSC00001.ARW` (24.8 MB) and `DSC00001.JPG` (4.1 MB) |
| Transfer speed | ✅ | RAW 24.8 MB in 2.4 s (about 10 MB/s). JPEG 4.1 MB in 0.4 s |
| Read all settings at once | ✅ | 29 settings and 6 controls, each with current value, allowed values and whether it can be changed |
| Battery level | ✅ | `0xD218`, in percent (read 50, later 46) |

File numbering is not predictable in this mode: the first test shot was `DSC00001`, a later one `DSC01532`.
Whether a copy is also saved to the SD card was not checked.

### What you cannot do

| Function | Result |
|---|---|
| Live view | ❌ Requesting the live view object `0xFFFFC002` never gets an answer. The request times out and the connection hangs until a USB reset. It is not known whether this is a camera limit or a detail of the minimal client (gphoto2 not tried) |
| Browse or download photos already on the card | ❌ The only storage reported is a virtual one (`0x10000`). `GetStorageInfo` on it stalls the connection. Use Mass Storage mode or a card reader instead |
| Change exposure in Intelligent Auto | ❌ Aperture, shutter speed, ISO, exposure compensation and exposure mode are reported as "display only" in this dial position. Other dial positions were not tested |

A stalled or hung connection recovers with a USB device reset (same effect as unplugging the cable).

### Settings

`Changeable` is what the camera reported in Intelligent Auto: **yes** (enabled), **shown only**
(value displayed, not changeable now) or **disabled**. Names marked "(gphoto2 name)" come from gphoto2's
code list. Codes with no name could not be identified.

| Code | Setting | Current value | Allowed values | Changeable |
|---|---|---|---|---|
| `0x5004` | Quality | 19 = RAW+JPEG | 2 Standard, 3 Fine, 16 RAW, 19 RAW+JPEG | **yes** |
| `0x5013` | Drive mode | 1 = single shot | 8 modes | **yes** |
| `0xD203` | Image size (gphoto2 name) | 1 = L | 1 L, 2 M, 3 S | **yes** |
| `0xD211` | Aspect ratio (gphoto2 name) | 1 = 3:2 | 1 3:2, 2 16:9 | **yes** |
| `0x5005` | White balance | 2 = Auto | 13 modes | disabled |
| `0xD20F` | Colour temperature | | 2500 to 9900 K in steps of 100 | disabled |
| `0xD210` | Colour fine tune G–M (gphoto2 name) | 128 = centre | 121 to 135 | disabled |
| `0xD21C` | Colour fine tune A–B (gphoto2 name) | 128 = centre | 121 to 135 | disabled |
| `0xD201` | Dynamic range optimizer (gphoto2 name) | 31 | 14 values | disabled |
| `0xD21B` | Picture effect (gphoto2 name) | `0x8000` = off | off only | disabled |
| `0x500B` | Metering mode | 1 | 3 modes | disabled |
| `0x500C` | Flash mode | 0 | 10 modes | disabled |
| `0x500E` | Exposure mode | `0x8000` = Intelligent Auto | 21 modes: M (1), P (2), A (3), S (4), Intelligent and Superior Auto, scene and movie modes | shown only |
| `0x5007` | Aperture | 400 = f/4.0 | | shown only |
| `0xD20D` | Shutter speed | `0x1003C` = 1/60 | | shown only |
| `0xD21E` | ISO | `0xFFFFFF` = Auto | Auto, 100 to 25600 and more (58 values) | shown only |
| `0x5010` | Exposure compensation | 0 | −5.0 to +5.0 EV in thirds (value ×1000) | shown only |
| `0xD200` | (±3.0 EV setting, probably flash compensation) | 0 | −3.0 to +3.0 EV in thirds | shown only |
| `0x500A` | Focus mode | 2 | 8 modes | shown only |
| `0xD213` | Focus indicator (gphoto2 name) | 1 | 6 states | shown only |
| `0xD218` | Battery level | 46 % | −1 to 100 | shown only |
| `0xD215` | Pictures waiting for the PC (gphoto2 name) | 0 | bit `0x8000` set when a shot is ready | read only |
| `0xD20E`, `0xD212`, `0xD214`, `0xD217`, `0xD219`, `0xD21D` | unidentified | | | read only |

### Controls

| Code | Control | Tested |
|---|---|---|
| `0xD2C1` | Shutter half press (autofocus), 2 = press, 1 = release | ✅ |
| `0xD2C2` | Shutter full press, 2 = press, 1 = release | ✅ |
| `0xD2C8` | Movie record button (gphoto2 name) | not tested |
| `0xD2C7` | Still image button (gphoto2 name) | not tested |
| `0xD2C3`, `0xD2C5` | unidentified | not tested |

### Technical reference

#### PTP operations reported by the camera

| Code | Operation | Observed |
|---|---|---|
| `0x1001` | GetDeviceInfo | ✅ |
| `0x1002` / `0x1003` | OpenSession / CloseSession | ✅ |
| `0x1004` | GetStorageIDs | ✅ returns `0x10000` only |
| `0x1005` | GetStorageInfo | ❌ stalls |
| `0x1006`, `0x1007`, `0x100A`, `0x101B` | GetNumObjects, GetObjectHandles, GetThumb, GetPartialObject | not tested |
| `0x1008` | GetObjectInfo | ✅ for `0xFFFFC001` (captured photo). Stalls for `0xFFFFC002` (live view) |
| `0x1009` | GetObject | ✅ for `0xFFFFC001`. No answer for `0xFFFFC002` |
| `0x9201` | Sony SDIO_Connect | ✅ phases 1, 2, 3 |
| `0x9202` | Sony SDIO_GetExtDeviceInfo | ✅ with parameter `0xC8`: lists 29 settings and 6 controls |
| `0x9205` | Sony SDIO_SetExtDevicePropValue | ✅ changes a setting (value sent in the setting's own data type) |
| `0x9207` | Sony SDIO_ControlDevice | ✅ used for the shutter controls |
| `0x9209` | Sony SDIO_GetAllExtDevicePropInfo | ✅ |

Events reported: `0xC201`, `0xC202`, `0xC203` (not used).
Image formats reported: `0x3801` (JPEG), `0xB101` (Sony RAW, ARW), `0xB301`.

#### Taking a photo, step by step

1. `SDIO_ControlDevice` `0xD2C1` = 2 (half press), wait about 0.5 s.
2. `SDIO_ControlDevice` `0xD2C2` = 2 (full press), then `0xD2C2` = 1 and `0xD2C1` = 1 (release).
3. Poll `SDIO_GetAllExtDevicePropInfo` until `0xD215` has bit `0x8000` set.
4. `GetObjectInfo` `0xFFFFC001` gives the file name, format and size. `GetObject` `0xFFFFC001` gives the file.
5. Repeat steps 3 and 4 while `0xD215` still has bit `0x8000` set (the second file of a RAW+JPEG pair).

---

## USB: Mass Storage

Camera menu: **USB Connection > Mass Storage**, camera connected to the PC by USB.
The camera shows its card to the PC as an ordinary USB disk. It cannot be controlled in this mode.

### Connection

| | |
|---|---|
| USB ID | `054c:07c4` (Sony, `ILCE-6000`). **Different from PC Remote** (`054c:094e`) |
| Interface | class 08 (Mass Storage), SCSI, bulk only. Kernel driver `usb-storage` |
| Disks | two: the **SD card** (here `sda`, 119 GB, one exFAT partition) and a **1 MB internal disk** (`sdb`, FAT, label `PMHOME`) |
| Disk name | vendor `Sony`, model `DSC` |
| Mounting | not mounted automatically on this PC. `udisksctl mount -b /dev/sda1 -o ro` mounts it read‑only without root |
| Identify the camera | follow `/sys/block/sdX/device` up to the USB device and check `idVendor` = `054c` |

`PMHOME` holds only two web links (`FOR_MAC.URL`, `FOR_WIN.URL`) and `INFO` and `LICENSE` folders:
the download pointer for Sony's PlayMemories Home software.

### What you can do

Everything on the card, read directly, including what Wi‑Fi never offers:

| Function | Works | Notes |
|---|---|---|
| JPEG photos | ✅ | 2,504 on the card |
| **RAW photos (`.ARW`)** | ✅ | 2,450 on the card. Each has a JPEG with the same name (RAW+JPEG shooting) |
| **Videos** | ✅ | 199 XAVC S clips |
| Photo thumbnails without decoding | ✅ | JPEG: 160×120 Exif thumbnail **and a 1616×1080 preview** stored after the main image (Multi‑Picture Format: `APP2 MPF`, second MP entry, 350–900 kB, read in 25–50 ms). ARW: 160×120 thumbnail and a 1616×1080 preview. Neither preview carries the orientation flag |
| Video thumbnails | ✅ | 1280×720 JPEG for each clip |
| Video length and recording date | ✅ | From the XML file next to each clip |
| Copy speed | ✅ | about 14 MB/s (a 24.9 MB RAW in 1.7 s, 95 MB in about 7 s) |
| Listing the whole card | ✅ | 2,703 items in 0.3 s (1.5 s right after mounting) |
| Reading many small parts of files | ⚠️ slow | about 19 ms per file (e.g. 16 kB headers of 268 JPEGs in 5 s), the same with 8 or 16 parallel reads. Avoid opening every file just to list a day |
| Write or delete files | not tested | The card was only ever mounted read‑only, so nothing on it could change |

### What you cannot do

| Function | Result |
|---|---|
| Shoot, live view, change settings | ❌ The camera appears as a disk only |

### Card layout

```
DCIM/100MSDCF/          photos: DSC07208.JPG + DSC07208.ARW, …       73 GB
PRIVATE/M4ROOT/CLIP/    XAVC S videos: C0001.MP4 + C0001M01.XML       31 GB
PRIVATE/M4ROOT/THMBNL/  video thumbnails: C0001T01.JPG (1280×720)
PRIVATE/M4ROOT/SUB/     empty
PRIVATE/M4ROOT/GENERAL/ empty
PRIVATE/AVCHD/BDMV/     AVCHD structure, no clips (STREAM/ empty)
MP_ROOT/100ANV01/       MP4 recording format folder, empty
PRIVATE/SONY/           SONYCARD.IND (card index)
AVF_INFO/               camera database files (AVIN0001.*, PRV00001.BIN)   69 MB
```

### Videos

| | |
|---|---|
| Format | XAVC S: MP4 container, H.264, 1920×1080 at 50 fps, about 50 Mbit/s |
| Audio | uncompressed PCM (16 bit, big endian), 1.5 Mbit/s |
| Extra track | a data track (camera metadata) |
| Sidecar XML | `NonRealTimeMeta`: recording date with time zone, length in frames, time code rate, camera model |
| Length | frames ÷ (time code rate × 2 when `halfStep="true"`): 312 frames at 25 × 2 = 6.24 s |
| Browser playback | not guaranteed: browsers often cannot play PCM audio in MP4. Players such as mpv or VLC can |

### File times

The camera writes its own local clock into the file times without a time zone. Linux shows them as UTC,
so reading a file's time **as UTC gives the camera clock exactly** (checked against the Wi‑Fi dates:
`DSC09764.JPG` → 13:50:02 both ways). The video XML has the same moment with its time zone
(`2026-10-27T13:55:19+02:00`).

### Orientation

Portrait photos are stored sideways with an orientation flag (Exif tag `0x0112`, e.g. 8 = rotate 90°).
The flag is in the JPEG and in the ARW, but **not in their embedded thumbnails and previews**, so those
must be rotated using the photo's flag.
