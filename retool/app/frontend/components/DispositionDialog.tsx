import { useEffect, useState } from 'react'
import { Alert, AlertDescription } from '../lib/shadcn/alert'
import { Button } from '../lib/shadcn/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../lib/shadcn/dialog'
import { Label } from '../lib/shadcn/label'
import { NativeSelect } from '../lib/shadcn/native-select'
import { Textarea } from '../lib/shadcn/textarea'
import { IMPACT_NOUN, money, plural } from '../utils/format'
import type { DispositionOption, Impact } from '../types'

type Props = {
  open: boolean
  ecoNumber: string
  impacts: Impact[]
  options: DispositionOption[]
  saving: boolean
  error: string | null
  onCancel: () => void
  onSave: (disposition: string, notes: string) => void
}

// One decision for one or more impacts of the same type. The database enforces the same rules
// (valid choice for the type, note required); checking here only saves a round trip.
export function DispositionDialog({ open, ecoNumber, impacts, options, saving, error, onCancel, onSave }: Props) {
  const type = impacts[0]?.impact_type
  const choices = options.filter((o) => o.impact_type === type)
  const current = impacts.length > 0 && impacts.every((i) => i.disposition === impacts[0]?.disposition)
    ? impacts[0]?.disposition ?? ''
    : ''
  const [disposition, setDisposition] = useState('')
  const [notes, setNotes] = useState('')

  useEffect(() => {
    if (open) {
      setDisposition(current)
      setNotes('')
    }
    // Reset only when the dialog opens, not while the user is editing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const exposure = impacts.filter((i) => i.counts_toward_exposure).reduce((sum, i) => sum + i.exposure_value, 0)
  const canSave = disposition !== '' && notes.trim() !== '' && !saving

  return (
    <Dialog open={open} onOpenChange={(o) => !o && !saving && onCancel()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Record a decision</DialogTitle>
          <DialogDescription>
            {ecoNumber} · {plural(impacts.length, type ? IMPACT_NOUN[type] : 'impact')}
            {exposure > 0 ? ` · ${money(exposure)} exposure` : ''}
          </DialogDescription>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-4">
          <ul className="max-h-32 overflow-y-auto rounded-md border bg-muted/40 px-3 py-2 font-mono text-xs">
            {impacts.map((i) => (
              <li key={i.impact_id}>
                {i.reference_id} · {i.part_number} rev {i.revision}
                {i.disposition_label ? <span className="text-muted-foreground"> (now: {i.disposition_label})</span> : null}
              </li>
            ))}
          </ul>
          <div className="flex flex-col gap-2">
            <Label htmlFor="disposition">Decision</Label>
            <NativeSelect id="disposition" value={disposition} onChange={(e) => setDisposition(e.target.value)}>
              <option value="" disabled>
                Choose…
              </option>
              {choices.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.label}
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="notes">Why (required)</Label>
            <Textarea
              id="notes"
              rows={4}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="e.g. Effectivity is five months out; consume rev A stock before the cut-in."
            />
          </div>
          <p className="text-xs text-muted-foreground">
            Saved under your Retool sign-in. Every change is kept in the ECO's history.
          </p>
          {error && (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={onCancel} disabled={saving}>
            Cancel
          </Button>
          <Button onClick={() => onSave(disposition, notes.trim())} disabled={!canSave}>
            {saving ? 'Saving…' : `Save for ${plural(impacts.length, 'impact')}`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
