import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import GoogleLoginButton, { isStagingHostname } from '@/components/auth/GoogleLoginButton'

describe('GoogleLoginButton', () => {
  it('renders with default label', () => {
    render(<GoogleLoginButton />)
    expect(screen.getByText('Continuar com o Google')).toBeDefined()
  })

  it('renders with custom label', () => {
    render(<GoogleLoginButton label="Cadastrar com o Google" />)
    expect(screen.getByText('Cadastrar com o Google')).toBeDefined()
  })

  it('detects staging hostnames to hide Google OAuth in Staging', () => {
    expect(isStagingHostname('sgi-staging.lfconsultoria.dpdns.org')).toBe(true)
    expect(isStagingHostname('SGI-STAGING.example.com')).toBe(true)
    expect(isStagingHostname('sgi.lfconsultoria.dpdns.org')).toBe(false)
    expect(isStagingHostname('localhost')).toBe(false)
  })
})
