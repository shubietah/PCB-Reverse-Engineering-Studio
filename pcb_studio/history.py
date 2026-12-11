"""Snapshot-based undo/redo for project dictionaries (GUI-independent).

The audit trail is never rolled back: undo and redo restore the project
content but keep the full audit list and append an undo/redo entry.
"""
import json, datetime


def _restore(snapshot, current, action, label):
    restored = json.loads(snapshot)
    restored['audit'] = list(current.get('audit', [])) + [{
        'time': datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat(),
        'action': action, 'detail': label or ''}]
    return restored


class History:
    def __init__(self, limit=200):
        self.limit = limit
        self.undo_stack = []
        self.redo_stack = []

    def clear(self):
        self.undo_stack.clear(); self.redo_stack.clear()

    def checkpoint(self, project, label=''):
        """Call BEFORE a mutation with the current project state."""
        self.undo_stack.append((label, json.dumps(project)))
        if len(self.undo_stack) > self.limit:
            del self.undo_stack[0]
        self.redo_stack.clear()

    def discard_last(self):
        """Drop the checkpoint for a mutation that failed or was cancelled."""
        if self.undo_stack:
            self.undo_stack.pop()

    def can_undo(self):
        return bool(self.undo_stack)

    def can_redo(self):
        return bool(self.redo_stack)

    def undo(self, project):
        if not self.undo_stack:
            return project, None
        label, snap = self.undo_stack.pop()
        self.redo_stack.append((label, json.dumps(project)))
        return _restore(snap, project, 'undo', label), label

    def redo(self, project):
        if not self.redo_stack:
            return project, None
        label, snap = self.redo_stack.pop()
        self.undo_stack.append((label, json.dumps(project)))
        return _restore(snap, project, 'redo', label), label
