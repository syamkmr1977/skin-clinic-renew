import type { ReactNode } from 'react'
import type { Tone } from './Misc'

// STUB (F-08-T4): the types are final; the component is built after the failing tests.

export type DayGridRow = { key: string; label: string }
export type DayGridColumn = { key: string | number; title: string }
export type DayGridCell = {
  key: string | number
  kind: 'free' | 'booked' | 'blocked' | 'past'
  /** Accessible name of the cell. */
  label: string
  tone?: Tone
  children?: ReactNode
  onSelect?: () => void
}

export function DayGrid(_props: {
  label: string
  columns: DayGridColumn[]
  rows: DayGridRow[]
  cells: (row: DayGridRow, column: DayGridColumn) => DayGridCell[]
}): ReactNode {
  return null
}
