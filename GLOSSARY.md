# Sony Remote

A personal app for a Sony a6000: bring photos and videos from the camera to the PC, and control the camera from the PC.

## Workspaces

**Workspace**:
One of the app's two main areas, **Gallery** or **Remote**, chosen on the home screen.
_Avoid_: card, tab, page, section

**Gallery**:
The **Workspace** for browsing the **Shots** on the **Memory card**, **Importing** them and running **Cleanup**.

**Remote**:
The **Workspace** for controlling the camera from the PC and taking photos.

**Stop motion**:
The **Workspace** for making a stop‑motion animation: taking **Frames** one by one from the PC, playing them back to check the movement and **Exporting** them as a video. It uses the same **Camera modes** as **Remote**.

**Memory card**:
The SD card inside the camera.
_Avoid_: card (on its own)

## Camera

**Camera mode**:
The camera's own connection setting, which decides what the PC can do with it. One of **Mass Storage**, **PC Remote**, **Send to Smartphone** or **Smart Remote**. Only one is active at a time, and it is changed only on the camera.
_Avoid_: connection type, state

**Transport**:
How the PC reaches the camera: USB or Wi‑Fi. Each **Camera mode** belongs to exactly one Transport.
_Avoid_: connection, link

**Camera Wi‑Fi**:
The Wi‑Fi network the camera creates and that the user has chosen as the camera's network.
_Avoid_: hotspot, access point

## Photos and videos

**Shot**:
One capture on the **Memory card**: a photo (its JPEG, its RAW, or both, sharing one name) or a video.
_Avoid_: picture, image, file, item

**RAW‑only Shot**:
A **Shot** that has a RAW file but no JPEG.

## Bringing Shots to the PC

**Import**:
Copying **Shots** from the **Memory card** to the **Import folder**.
_Avoid_: download, pull, transfer, backup

**Import folder**:
The PC folder that **Imports** go to.
_Avoid_: download folder, library

**Import log**:
The app's lasting record of every file it has **Imported**, kept independently of what later happens to the copies on the PC.
_Avoid_: history, database, index

**Imported**:
Said of a **Shot** whose files all appear in the **Import log**.

**Partly imported**:
Said of a **Shot** with some, but not all, of its files in the **Import log**: typically the JPEG without the RAW.
_Avoid_: half imported, incomplete

**Backed up**:
Said of a **Shot** that is **Imported** and whose copies still exist, unchanged, on the PC.
_Avoid_: saved, safe, copied

**Cleanup**:
Deleting **Backed up** **Shots** from the **Memory card**, chosen by the user from the **Cleanup window**.
_Avoid_: purge, wipe, free space

**Delete**:
To remove a **Shot**'s files from the **Memory card**, from the **Gallery**. Any **Shot** can be deleted, after a confirmation; one that is not **Backed up** also needs the user to accept a warning that it will be lost. **Cleanup** is the comfortable way to delete many **Backed up** **Shots** at once.
_Avoid_: erase, trash, remove (a **Frame** is removed, a **Shot** is deleted)

**Cleanup window**:
The span of capture dates offered for **Cleanup**: from the oldest **Shot** on the **Memory card** to a chosen number of months after it.
_Avoid_: range, period

## Remote

**Remote folder**:
The PC folder for photos taken during a **Remote** session.
_Avoid_: capture folder, tether folder

**Preview**:
The reduced copy of a photo that the camera sends during a **Remote** session over Wi‑Fi, while the original stays on the **Memory card**.
_Avoid_: postview, thumbnail

## Stop motion

**Stop‑motion session**:
One animation being made: its ordered **Frames**, kept together in their own folder inside the **Stop‑motion folder**. When the **Stop motion** Workspace opens, the user continues an earlier session or starts a new one. Called just "session" inside the Stop motion Workspace.
_Avoid_: sequence, project, take, clip

**Frame**:
One photo of a **Stop‑motion session**, taken from the **Stop motion** Workspace and numbered in shooting order. Over USB it is the full photo (JPEG, RAW or both); over Wi‑Fi it is a **Preview**.
_Avoid_: picture, Shot (a Frame is not on the **Memory card** over USB)

**Onion skin**:
The previous **Frame** shown see‑through over the live view, to line up the next one. Only over Wi‑Fi, which has live view.

**Stop‑motion folder**:
The folder on the PC where **Stop‑motion sessions** are saved.

**Export**:
Turning the **Frames** of a **Stop‑motion session** into one video file (MP4, MKV, WebM or GIF) at a chosen frame rate and size. The video is saved in the session's folder.
_Avoid_: render, save as video
