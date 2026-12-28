import { useEffect, useState } from 'react';
import { Button, Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle, Textarea } from '@ury/ui';
import type { ChefBlock } from '../../services/chefProduction';
import { __ } from '../../i18n';
import { blockLabel, localReleaseTime } from './blocks';

export interface ReleaseOverrideDialogProps {
  /** Block to submit early; the dialog is closed when null. */
  block: ChefBlock | null;
  busy: boolean;
  onCancel: () => void;
  onConfirm: (reason: string) => void;
}

/** Asks for the reason before a block is submitted ahead of its release time. */
export function ReleaseOverrideDialog({ block, busy, onCancel, onConfirm }: ReleaseOverrideDialogProps) {
  const [reason, setReason] = useState('');
  useEffect(() => setReason(''), [block?.production_plan]);

  const trimmed = reason.trim();

  return (
    <Dialog
      open={block !== null}
      onOpenChange={(open) => {
        if (!open && !busy) onCancel();
      }}
      closeOnEscape={!busy}
    >
      <DialogContent onClose={busy ? undefined : onCancel}>
        {block && (
          <>
            <DialogHeader>
              <DialogTitle>{__('Submit before release time')}</DialogTitle>
              <p className="text-sm text-text-tertiary">
                {blockLabel(block)} · {__('Releases at {0}', [localReleaseTime(block.release_at)])}
              </p>
            </DialogHeader>
            <div className="px-6 pb-5">
              <label htmlFor="release-override-reason" className="mb-2 block text-sm font-medium text-foreground">
                {__('Override reason')}
              </label>
              <Textarea
                id="release-override-reason"
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                placeholder={__('Why this block should run before its release time')}
                className="h-24 resize-none"
                disabled={busy}
              />
              <p className="pt-2 text-xs text-text-tertiary">
                {__('The reason is recorded on the Production Plan.')}
              </p>
            </div>
            <DialogFooter>
              <Button type="button" variant="secondary" onClick={onCancel} disabled={busy}>
                {__('Cancel')}
              </Button>
              <Button type="button" onClick={() => onConfirm(trimmed)} disabled={busy || trimmed === ''}>
                {busy ? __('Submitting...') : __('Submit early')}
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
