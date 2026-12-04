import { render, screen } from '@testing-library/react'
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
