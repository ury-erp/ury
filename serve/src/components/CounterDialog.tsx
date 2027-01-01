import { Button, Dialog, DialogContent, DialogHeader, DialogTitle } from '@ury/ui'
import { t } from '../i18n'

interface Props {
  open: boolean
  counters: string[]
  lastCounter: string | null
  onSelect: (counter: string) => void
  onClose: () => void
}

export default function CounterDialog({ open, counters, lastCounter, onSelect, onClose }: Props) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent onClose={onClose} aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{t('tables.which_counter')}</DialogTitle>
        </DialogHeader>
        <div className="flex flex-col gap-2 p-4">
          {counters.map((counter) => (
            <Button
              key={counter}
              size="lg"
              variant={counter === lastCounter ? 'default' : 'outline'}
              aria-pressed={counter === lastCounter}
              onClick={() => onSelect(counter)}
            >
              {counter}
            </Button>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}
