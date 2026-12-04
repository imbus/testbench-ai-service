import { useTranslation } from 'react-i18next'

/**
 * The footer's fixed height. Screens that fill the viewport below the 52px
 * top bar (the nav rail, the prompt editor) subtract it as well, so the page
 * never grows a scrollbar just to reveal the footer.
 */
export const FOOTER_HEIGHT = 32

interface FooterProps {
  /** The running service's version, from /status. Absent until it lands. */
  version?: string
}

/**
 * The console's footer: names the product and the version that is running.
 *
 * The version comes from the same /status payload the Status card shows, so
 * the two can never disagree. Until it lands the footer keeps its height and
 * leaves the version out rather than showing a placeholder.
 */
export function Footer({ version }: FooterProps) {
  const { t } = useTranslation()
  return (
    <footer
      className="text-muted"
      style={{
        flex: 'none',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'flex-end',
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
      <span>TestBench AI Service</span>
      {version && (
        <>
          <span aria-hidden="true">·</span>
          <span style={{ fontFamily: 'var(--font-code)' }}>{t('footerVersion', { version })}</span>
        </>
      )}
    </footer>
  )
}
