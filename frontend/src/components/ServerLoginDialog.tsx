import { useState } from 'react'
import { Button } from 'primereact/button'
import { InputText } from 'primereact/inputtext'
import { Message } from 'primereact/message'
import { Password } from 'primereact/password'
import { useTranslation } from 'react-i18next'
import { Modal } from './Modal'

/**
 * The login that gates a change of `tb_server_url`.
 *
 * Opens over the diff dialog when the operator applies a change that points
 * the service at another TestBench. The credentials are sent along with the
 * apply; the server signs in at the NEW server with them and only writes the
 * change if that account is an Administrator there. A refusal is shown here,
 * so the operator can correct the credentials without starting over.
 */
export function ServerLoginDialog({
  url,
  busy,
  error,
  onSubmit,
  onCancel,
}: {
  /** The server the login is made at. */
  url: string
  busy: boolean
  /** Why the last attempt was refused, or null. */
  error: string | null
  onSubmit: (username: string, password: string) => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const complete = username !== '' && password !== ''

  return (
    <Modal label={t('serverLoginTitle')} width={460}>
      <form
        style={{ display: 'flex', flexDirection: 'column', gap: 12 }}
        onSubmit={(event) => {
          event.preventDefault()
          if (complete && !busy) onSubmit(username, password)
        }}
      >
        <h3 style={{ margin: 0 }}>{t('serverLoginTitle')}</h3>
        <div style={{ fontSize: 13 }}>{t('serverLoginNeeded')}</div>
        <code style={{ fontSize: 12.5, wordBreak: 'break-all' }}>{url}</code>

        <div className="field">
          <label htmlFor="server-login-user">{t('username')}</label>
          <InputText
            id="server-login-user"
            autoComplete="off"
            autoFocus
            style={{ width: '100%' }}
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
        </div>

        <div className="field">
          <label htmlFor="server-login-pass">{t('password')}</label>
          <Password
            inputId="server-login-pass"
            feedback={false}
            autoComplete="off"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            style={{ display: 'flex' }}
            inputStyle={{ width: '100%' }}
          />
        </div>

        {error && (
          <Message severity="error" style={{ justifyContent: 'flex-start' }} text={error} />
        )}

        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <Button type="button" outlined label={t('cancel')} onClick={onCancel} disabled={busy} />
          <Button
            type="submit"
            label={busy ? t('applying') : t('serverLoginSubmit')}
            disabled={!complete || busy}
          />
        </div>
      </form>
    </Modal>
  )
}
