import { useState } from 'react';
import { Button, Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle, Textarea } from '@ury/ui';
import { t } from '../../../i18n';
import { usePOSStore } from '../../../store/pos-store';
import { seatOf, toggleSeat } from './seat-note';

const MIN_SEATS = 4;

/** The line note, with seat chips that write into it. */
export function LineNoteDialog({ initialNote, onSave, onClose }: {
  initialNote: string;
  onSave: (note: string) => void;
  onClose: () => void;
}) {
  const pax = usePOSStore(s => s.noOfPax);
  const [note, setNote] = useState(initialNote);
  const seats = Array.from({ length: Math.max(pax || 0, MIN_SEATS) }, (_, index) => index + 1);
  const selected = seatOf(note);

  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent onClose={onClose}>
        <DialogHeader>
          <DialogTitle>{t('comment.title')}</DialogTitle>
        </DialogHeader>
        <div className="space-y-3 px-6 pb-2">
          <div className="flex max-h-32 flex-wrap gap-2 overflow-y-auto">
            {seats.map(seat => (
              <Button
                key={seat}
                type="button"
                variant={selected === seat ? 'default' : 'outline'}
                className="h-11"
                aria-pressed={selected === seat}
                onClick={() => setNote(value => toggleSeat(value, seat))}
              >
                {t('register_extras.seat', { number: seat })}
              </Button>
            ))}
          </div>
          <Textarea
            aria-label={t('comment.label')}
            placeholder={t('comment.placeholder')}
            className="h-32 resize-none"
            value={note}
            onChange={event => setNote(event.target.value)}
            autoFocus
          />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button
            onClick={() => {
              onSave(note);
              onClose();
            }}
          >
            {t('comment.save_button')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
