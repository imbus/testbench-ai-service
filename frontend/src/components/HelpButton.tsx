import { useTranslation } from 'react-i18next'

/** Where the service's user documentation starts. */
export const DOCS_URL =
  'https://imbus.github.io/testbench-ecosystem-documentation/testbench-ai-service/intro'

/**
 * Opens the documentation in a new tab. A real link rather than a button, so
 * middle-click, "copy link" and the status-bar preview work as operators
 * expect; it borrows PrimeReact's round text-button classes to sit flush with
 * the theme toggle beside it.
 */
export function HelpButton({ size = 36 }: { size?: number }) {
  const { t } = useTranslation()
  return (
    <a
      href={DOCS_URL}
      target="_blank"
      rel="noopener noreferrer"
      className="p-button p-component p-button-text p-button-rounded p-button-icon-only"
      style={{ width: size, height: size, padding: 0, justifyContent: 'center' }}
      aria-label={t('help')}
      title={t('help')}
    >
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        aria-hidden="true"
      >
        <circle cx="12" cy="12" r="9" />
        <path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6" />
        <circle cx="12" cy="17" r="0.6" fill="currentColor" />
      </svg>
    </a>
  )
}
