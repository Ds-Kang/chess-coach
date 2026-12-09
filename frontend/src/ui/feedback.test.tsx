import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { buttonClass } from './cx'
import { EmptyState, ErrorBanner, ProgressBar, SkeletonList } from './Feedback'
import { InlineConfirm } from './InlineConfirm'
import { Panel } from './Panel'

describe('status pieces', () => {
  it('ErrorBanner is an alert, with a retry button only when asked', () => {
    const onRetry = vi.fn()
    const { container } = render(
      <>
        <ErrorBanner>Plain failure</ErrorBanner>
        <ErrorBanner onRetry={onRetry} retryLabel="Again" className="extra" style={{ marginTop: 4 }}>
          <span>Broke off</span>
        </ErrorBanner>
      </>,
    )
    const [plain, retry] = screen.getAllByRole('alert')
    expect(plain).toHaveAttribute('class', 'error-banner')
    expect(plain.querySelector('button')).toBeNull()
    expect(retry).toHaveClass('error-banner', 'extra')
    expect(retry).toHaveStyle({ marginTop: '4px' })
    fireEvent.click(screen.getByRole('button', { name: 'Again' }))
    expect(onRetry).toHaveBeenCalledOnce()
    expect(container.querySelectorAll('div.error-banner')).toHaveLength(2)
  })

  it('EmptyState puts the decorative icon before the sentence', () => {
    const { container } = render(
      <>
        <EmptyState icon="♙">
          <p>No games</p>
        </EmptyState>
        <EmptyState>Nothing yet</EmptyState>
      </>,
    )
    const [withIcon, textOnly] = container.querySelectorAll('.empty-state')
    expect(withIcon.firstElementChild).toHaveClass('empty-icon')
    expect(withIcon.firstElementChild).toHaveAttribute('aria-hidden', 'true')
    expect(textOnly.innerHTML).toBe('Nothing yet')
  })

  it('SkeletonList draws busy rows with an off-screen label', () => {
    const { container } = render(<SkeletonList count={3} kind="board" label="loading" className="defer-indicator" />)
    const box = container.firstElementChild!
    expect(box).toHaveAttribute('aria-busy', 'true')
    expect(box).toHaveClass('defer-indicator')
    expect(box.querySelectorAll('.skeleton.skeleton-board')).toHaveLength(3)
    expect(screen.getByText('loading')).toHaveClass('visually-hidden')
  })

  it('ProgressBar is a named progressbar, an indeterminate one, or decoration', () => {
    const { container } = render(
      <>
        <ProgressBar ratio={0.25} value={1} max={4} valueText="1 of 4" label="Known" />
        <ProgressBar label="Unknown" />
        <ProgressBar ratio={0.5} />
      </>,
    )
    const known = screen.getByRole('progressbar', { name: 'Known' })
    expect(known).toHaveAttribute('aria-valuenow', '1')
    expect(known).toHaveAttribute('aria-valuemin', '0')
    expect(known).toHaveAttribute('aria-valuemax', '4')
    expect(known).toHaveAttribute('aria-valuetext', '1 of 4')
    expect(known).toHaveStyle({ transform: 'scaleX(0.25)' })
    const unknown = screen.getByRole('progressbar', { name: 'Unknown' })
    expect(unknown).toHaveClass('progress-bar', 'progress-indeterminate')
    expect(unknown).not.toHaveAttribute('aria-valuenow')
    expect(unknown).not.toHaveAttribute('aria-valuemin')
    expect(screen.getAllByRole('progressbar')).toHaveLength(2)
    expect(container.querySelectorAll('.progress > .progress-bar')).toHaveLength(3)
  })
})

describe('InlineConfirm', () => {
  it('confirms, cancels with Escape or keep, and stays open while blocked', () => {
    const onConfirm = vi.fn()
    const onCancel = vi.fn()
    const { rerender } = render(
      <InlineConfirm
        className="row-actions"
        label="Delete Nf3?"
        text="Delete it?"
        confirmLabel="Delete"
        confirmName="Delete Nf3"
        onConfirm={onConfirm}
        keepId="keep-1"
        keepLabel="Keep"
        onCancel={onCancel}
      />,
    )
    const group = screen.getByRole('group', { name: 'Delete Nf3?' })
    expect(group).toHaveClass('row-actions')
    fireEvent.click(screen.getByRole('button', { name: 'Delete Nf3' }))
    expect(onConfirm).toHaveBeenCalledOnce()
    fireEvent.keyDown(group, { key: 'Escape' })
    fireEvent.click(screen.getByRole('button', { name: 'Keep' }))
    expect(onCancel).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('button', { name: 'Keep' })).toHaveAttribute('id', 'keep-1')

    rerender(
      <InlineConfirm
        className="row-actions"
        label="Delete Nf3?"
        text="Delete it?"
        confirmLabel="Deleting"
        confirmDisabled
        onConfirm={onConfirm}
        keepId="keep-1"
        keepLabel="Keep"
        onCancel={onCancel}
        blocked
      />,
    )
    expect(screen.getByRole('button', { name: 'Deleting' })).toHaveAttribute('aria-disabled', 'true')
    fireEvent.keyDown(screen.getByRole('group'), { key: 'Escape' })
    fireEvent.click(screen.getByRole('button', { name: 'Keep' }))
    expect(onCancel).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('button', { name: 'Keep' })).toHaveAttribute('aria-disabled', 'true')
  })
})

describe('class helpers and panel title', () => {
  it('buttonClass gives the Button classes for links that look like buttons', () => {
    expect(buttonClass()).toBe('btn')
    expect(buttonClass('primary', 'wide')).toBe('btn btn-primary wide')
  })

  it('Panel can make its title a focus target', () => {
    render(
      <Panel title="Variations" titleId="var-title" focusableTitle>
        <p>body</p>
      </Panel>,
    )
    expect(screen.getByRole('heading', { name: 'Variations' })).toHaveAttribute('tabindex', '-1')
    expect(screen.getByRole('region', { name: 'Variations' })).toHaveAttribute('aria-labelledby', 'var-title')
  })
})
