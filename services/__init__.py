# Service layer: stateful operations that sit between the HTTP routes and the
# pure save/ + vault_boxes layers — trainer/vault context, the undo stack, the
# pre-download integrity gate, paired (save + vault) backups, save fingerprints,
# and the time-machine diff. Extracted from app.py in phase 6 of the breakup.
