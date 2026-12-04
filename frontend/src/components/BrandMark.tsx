import logoSvg from '../assets/testbench-logo.svg?raw'

/** Width over height of the official logo's viewBox (6799 x 1043). */
const LOGO_ASPECT = 6799 / 1043

/**
 * The console's identity: the official TestBench logo (assets/testbench-logo.svg,
 * the green mark with the "TestBench" wordmark) followed by "AI Service".
 *
 * The SVG is inlined rather than loaded through an <img>: its "Test" is drawn
 * in `currentColor`, and only an inline SVG inherits the theme's text colour,
 * so the wordmark stays readable in the dark theme. Its <title> and
 * aria-label name it "TestBench" for assistive tech and text queries alike.
 *
 * Two sizes: a 36px-high logo over a 24px suffix on the login card, 26px over
 * 20px in the top bar.
 */
export function BrandMark({ size, subtitle }: { size: 'login' | 'header'; subtitle?: string }) {
  const login = size === 'login'
  const height = login ? 36 : 26
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: login ? 6 : 0 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: login ? 10 : 8 }}>
        <span
          style={{
            display: 'inline-flex',
            flex: 'none',
            height,
            width: Math.round(height * LOGO_ASPECT),
            color: 'var(--color-text)',
          }}
          dangerouslySetInnerHTML={{ __html: logoSvg }}
        />{' '}
        <span
          style={{
            fontFamily: 'var(--font-heading)',
            fontWeight: 400,
            fontSize: login ? 24 : 20,
            lineHeight: 1.1,
            whiteSpace: 'nowrap',
          }}
        >
          AI Service
        </span>
      </div>
      {subtitle && (
        <div className="text-muted" style={{ fontSize: 12 }}>
          {subtitle}
        </div>
      )}
    </div>
  )
}
