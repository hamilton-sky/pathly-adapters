import React from 'react'
import { Tooltip } from '../ui'
import styles from './TopBar.module.css'

/** Corner brand mark — clicking returns to the project picker (home). */
export function SkyTowerLogo({ onHome }: { onHome: () => void }): JSX.Element {
  return (
    <Tooltip label="Back to home" placement="bottom">
      <button type="button" className={styles.logoBtn} onClick={onHome} aria-label="Back to home">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <g stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round">
            <path d="M12 2v4M3 6h18l-3 6H6zM9 12 7 22m8-10 2 10M5 22h14" />
            <path d="M9 6l1 6m5-6-1 6" />
          </g>
        </svg>
      </button>
    </Tooltip>
  )
}
