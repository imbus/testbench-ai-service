import logoSvg from '../assets/testbench-ai-service-logo.svg?raw'

/** Width over height of the logo's viewBox (12662 x 1043). */
const LOGO_ASPECT = 12662 / 1043

/**
 * The console's identity: the TestBench AI Service logo
 * (assets/testbench-ai-service-logo.svg, the official TestBench logo followed
 * by "AI Service" as outlines).
 *
 * The SVG is inlined rather than loaded through an <img>: its "Test" and
 * "AI Service" are drawn in `currentColor`, and only an inline SVG inherits
 * the theme's text colour, so the wordmark stays readable in the dark theme.
 * Its <title> and aria-label name it "TestBench AI Service" for assistive tech
 * and text queries alike.
 *
 * Two sizes: 28px high on the login card (the widest that fits it), 26px in the top bar.
 */
export function BrandMark({ size, subtitle }: { size: 'login' | 'header'; subtitle?: string }) {
  const login = size === 'login'
  const height = login ? 28 : 26
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: login ? 6 : 0 }}>
      <span
        style={{
          display: 'inline-flex',
          flex: 'none',
          height,
          width: Math.round(height * LOGO_ASPECT),
          color: 'var(--color-text)',
        }}
        dangerouslySetInnerHTML={{ __html: logoSvg }}
      />
      {subtitle && (
        <div className="text-muted" style={{ fontSize: 12 }}>
          {subtitle}
        </div>
      )}
    </div>
  )
}
