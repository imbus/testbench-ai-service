import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Footer } from './Footer'
import { i18n } from '../i18n'

it('shows the running version once status has landed', () => {
  render(<Footer version="1.4.0rc3" />)

  expect(screen.getByRole('contentinfo')).toHaveTextContent('TestBench AI Service')
  expect(screen.getByRole('contentinfo')).toHaveTextContent('Version 1.4.0rc3')
})

it('leaves the version out while status is still loading', () => {
  render(<Footer />)

  expect(screen.getByRole('contentinfo')).not.toHaveTextContent('Version')
})

it('labels the version in German too', async () => {
  await i18n.changeLanguage('de')
  try {
    render(<Footer version="1.4.0" />)
    expect(screen.getByRole('contentinfo')).toHaveTextContent('Version 1.4.0')
  } finally {
    await i18n.changeLanguage('en')
  }
})

it('shows the copyright and opens the legal notice from the footer', async () => {
  await i18n.changeLanguage('en')
  const user = userEvent.setup()
  render(<Footer version="1.4.0" />)

  expect(screen.getByRole('contentinfo')).toHaveTextContent('Copyright © imbus AG 2026')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Legal notice' }))

  const dialog = screen.getByRole('dialog', { name: 'Legal notice' })
  expect(dialog).toHaveTextContent('imbus AG')
  expect(dialog).toHaveTextContent('Kleinseebacher Straße 9')
  expect(dialog).toHaveTextContent('91096 Möhrendorf')
  expect(dialog).toHaveTextContent('Germany')
  expect(dialog).toHaveTextContent('All rights reserved.')
  expect(screen.getByRole('link', { name: 'www.testbench.com' })).toHaveAttribute(
    'href',
    'https://www.testbench.com',
  )
  expect(screen.getByRole('link', { name: 'support@imbus.de' })).toHaveAttribute(
    'href',
    'mailto:support@imbus.de',
  )

  await user.click(screen.getByRole('button', { name: 'Close' }))
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

it('calls it Impressum in German', async () => {
  await i18n.changeLanguage('de')
  try {
    const user = userEvent.setup()
    render(<Footer />)
    await user.click(screen.getByRole('button', { name: 'Impressum' }))
    const dialog = screen.getByRole('dialog', { name: 'Impressum' })
    expect(dialog).toHaveTextContent('Deutschland')
    expect(dialog).toHaveTextContent('Alle Rechte vorbehalten.')
  } finally {
    await i18n.changeLanguage('en')
  }
})
