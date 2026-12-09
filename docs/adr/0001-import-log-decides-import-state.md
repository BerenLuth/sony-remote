# The Import log decides whether a Shot is Imported or Backed up

Whether a **Shot** is **Imported** comes from the app's own **Import log**, not from looking at what is in the **Import folder**. The log records every imported file with its identity, checksum and PC path, so the state stays correct when the user renames, moves or deletes copies on the PC, and **Backed up** can be proven (copy present and checksum unchanged) before **Cleanup** deletes anything from the camera.

## Considered Options

- **Look in the Import folder** (file with the same name and size): no state to keep, but it breaks as soon as files are reorganised on the PC, cannot tell an edited copy from the original, and cannot prove a backup before deletion.

## Consequences

- Deleting or losing `~/.config/sony-remote/import-log.jsonl` makes every Shot look not imported again.
- A copy moved inside the Import folder is found again by name, size and checksum, and the log is updated. Copies moved outside it are not searched for.
