import type { ReactNode } from 'react'

/**
 * The prototype's journey card (.journey): the treatment with its status, a progress bar and a few
 * muted lines. The whole card is one button that opens the journey; ``selected`` marks the open one.
 */
export function JourneyCard({
  title,
  subtitle,
  status,
  progress,
  lines = [],
  selected,
  label,
  onOpen,
}: {
  title: ReactNode
  subtitle?: ReactNode
  status: ReactNode
  progress?: ReactNode
  lines?: ReactNode[]
  selected?: boolean
  /** The button's name for screen readers. */
  label: string
  onOpen: () => void
}) {
  return (
    <button type="button" className="journey-card" aria-label={label} aria-pressed={selected} onClick={onOpen}>
      <span className="flex items-start justify-between gap-2">
        <span className="flex min-w-0 flex-col">
          <b>{title}</b>
          {subtitle ? <span className="text-[12.5px] text-muted">{subtitle}</span> : null}
        </span>
        {status}
      </span>
      {progress}
      {lines.map((line, i) => (
        <span key={i} className="text-[12.5px] text-muted">
          {line}
        </span>
      ))}
    </button>
  )
}
