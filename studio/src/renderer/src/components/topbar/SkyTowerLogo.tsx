import React from 'react'
import icon from '../../assets/sky-tower.png'
import { Tooltip } from '../ui'
import styles from './TopBar.module.css'

/** Corner brand mark — clicking returns to the project picker (home). */
export function SkyTowerLogo({ onHome }: { onHome: () => void }): JSX.Element {
  return (
    <Tooltip label="Back to home" placement="bottom">
      <button type="button" className={styles.logoBtn} onClick={onHome} aria-label="Back to home">
        <img src={icon} width={24} height={24} alt="" draggable={false} />
      </button>
    </Tooltip>
  )
}
