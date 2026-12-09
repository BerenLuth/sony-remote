# A camera file is identified by name, capture time and size

The same file must be recognised whether it is listed over Wi‑Fi (Send to Smartphone) or over USB (Mass Storage), so that nothing is imported twice. A file is identified by its camera file name, its capture time to the second and its size. Both Transports report these three values without transferring the file, and they were checked to agree (`DSC09764.JPG`: 13:50:02 and the same size both ways). The name alone is not enough: the camera's numbering wraps after DSC09999.

## Considered Options

- **Content checksum as the identity:** exact, but over Wi‑Fi it means downloading every file at about 3.5 MB/s just to decide whether it was already imported. Checksums are still computed during each import and kept in the Import log to verify the PC copies.
