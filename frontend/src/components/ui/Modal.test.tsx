import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import Modal from './Modal'

describe('Modal accessibility (focus trap and focus restore)', () => {
  it('traps Tab focus inside the modal and restores focus when closed', () => {
    const onClose = vi.fn()
    const trigger = document.createElement('button')
    trigger.textContent = 'Abrir'
    document.body.appendChild(trigger)
    trigger.focus()

    const { rerender } = render(
      <Modal open={true} onClose={onClose} title="Teste A11y">
        <button type="button">Ação 1</button>
        <button type="button">Ação 2</button>
      </Modal>
    )

    const closeBtn = screen.getByLabelText('Fechar modal')
    const action2 = screen.getByText('Ação 2')

    // Foco inicial vai para o primeiro elemento focável do painel (botão fechar)
    expect(document.activeElement).toBe(closeBtn)

    // Shift+Tab no primeiro elemento cicla para o último
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true })
    expect(document.activeElement).toBe(action2)

    // Tab no último elemento cicla de volta para o primeiro
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: false })
    expect(document.activeElement).toBe(closeBtn)

    // Escape fecha o modal
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)

    // Ao fechar, restaura o foco no botão original
    rerender(
      <Modal open={false} onClose={onClose} title="Teste A11y">
        <button type="button">Ação 1</button>
        <button type="button">Ação 2</button>
      </Modal>
    )
    expect(document.activeElement).toBe(trigger)
    trigger.remove()
  })

  it('preserves input focus when parent re-renders with a new inline onClose callback', () => {
    const firstClose = vi.fn()
    const secondClose = vi.fn()

    const { rerender } = render(
      <Modal open={true} onClose={firstClose} title="Nova carteira">
        <input aria-label="Nome" defaultValue="" />
      </Modal>
    )

    const input = screen.getByLabelText('Nome')
    input.focus()
    expect(document.activeElement).toBe(input)

    rerender(
      <Modal open={true} onClose={secondClose} title="Nova carteira">
        <input aria-label="Nome" defaultValue="A" />
      </Modal>
    )

    expect(document.activeElement).toBe(input)

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(firstClose).not.toHaveBeenCalled()
    expect(secondClose).toHaveBeenCalledTimes(1)
  })
})
