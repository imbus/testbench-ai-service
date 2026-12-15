import { useState } from 'react'
import { Button } from 'primereact/button'
import { useTranslation } from 'react-i18next'
import { Modal } from './Modal'

/**
 * The footer's fixed height. Screens that fill the viewport below the 52px
 * top bar (the nav rail, the prompt editor) subtract it as well, so the page
 * never grows a scrollbar just to reveal the footer.
 */
export const FOOTER_HEIGHT = 32

/** The service was first published in 2026, so the copyright starts there. */
const COPYRIGHT = 'Copyright © imbus AG 2026'

interface FooterProps {
  /** The running service's version, from /status. Absent until it lands. */
  version?: string
}

/**
 * The console's footer: the copyright and the legal notice on the left, the
 * product and the version that is running on the right.
 *
 * The version comes from the same /status payload the Status card shows, so
 * the two can never disagree. Until it lands the footer keeps its height and
 * leaves the version out rather than showing a placeholder.
 *
 * The full legal notice does not fit the 32px bar, so the link opens it in a
 * dialog.
 */
export function Footer({ version }: FooterProps) {
  const { t } = useTranslation()
  const [imprintOpen, setImprintOpen] = useState(false)
  return (
    <footer
      className="text-muted"
      style={{
        flex: 'none',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: 8,
        height: FOOTER_HEIGHT,
        padding: '0 16px',
        borderTop: '1px solid var(--color-divider)',
        background: 'var(--color-bg)',
        // Pinned like the top bar, so a long screen scrolls between the two.
        position: 'sticky',
        bottom: 0,
        zIndex: 5,
        fontSize: 12,
        whiteSpace: 'nowrap',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span>{COPYRIGHT}</span>
        <span aria-hidden="true">·</span>
        <button
          type="button"
          className="tb-link-button"
          aria-haspopup="dialog"
          onClick={() => setImprintOpen(true)}
        >
          {t('imprint')}
        </button>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span>TestBench AI Service</span>
        {version && (
          <>
            <span aria-hidden="true">·</span>
            <span style={{ fontFamily: 'var(--font-code)' }}>
              {t('footerVersion', { version })}
            </span>
          </>
        )}
      </div>
      {imprintOpen && <ImprintDialog onClose={() => setImprintOpen(false)} />}
    </footer>
  )
}

/** The legal notice (Impressum): who publishes the service and how to reach them. */
function ImprintDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  return (
    <Modal label={t('imprint')} width={440}>
      <h3 style={{ margin: 0 }}>{t('imprint')}</h3>
      <address style={{ fontStyle: 'normal', display: 'flex', flexDirection: 'column' }}>
        <strong>imbus AG</strong>
        <span>Kleinseebacher Straße 9</span>
        <span>91096 Möhrendorf</span>
        <span>{t('imprintCountry')}</span>
      </address>
      <div style={{ display: 'grid', gridTemplateColumns: '72px 1fr', rowGap: 4 }}>
        <span className="text-muted">{t('imprintWeb')}</span>
        <a href="https://www.testbench.com" target="_blank" rel="noopener noreferrer">
          www.testbench.com
        </a>
        <span className="text-muted">{t('imprintEmail')}</span>
        <a href="mailto:support@imbus.de">support@imbus.de</a>
      </div>
      <div
        className="text-muted"
        style={{ borderTop: '1px solid var(--color-divider)', paddingTop: 12, fontSize: 13 }}
      >
        {COPYRIGHT}.
        <br />
        {t('imprintRights')}
      </div>
      <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <Button type="button" label={t('close')} onClick={onClose} autoFocus />
      </div>
    </Modal>
  )
}
