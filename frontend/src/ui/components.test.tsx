import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { Button } from './Button'
import { ChipButton } from './Chip'
import { cx } from './cx'
import { Panel } from './Panel'
import { Segmented } from './Segmented'

describe('ui components', () => {
  it('cx joins the truthy names', () => {
    expect(cx('btn', false, null, undefined, '', 'btn-primary')).toBe('btn btn-primary')
  })

  it('Button maps the variant to its class and never submits by default', () => {
    render(
      <form>
        <Button>Plain</Button>
        <Button variant="primary" className="extra">
          Go
        </Button>
        <Button type="submit" variant="quiet">
          Send
        </Button>
      </form>,
    )
    expect(screen.getByRole('button', { name: 'Plain' })).toHaveAttribute('class', 'btn')
    expect(screen.getByRole('button', { name: 'Plain' })).toHaveAttribute('type', 'button')
    expect(screen.getByRole('button', { name: 'Go' })).toHaveAttribute('class', 'btn btn-primary extra')
    expect(screen.getByRole('button', { name: 'Send' })).toHaveAttribute('type', 'submit')
  })

  it('Panel labels its region by the title, with actions in the header or a hidden title', () => {
    render(
      <>
        <Panel title="Coach" actions={<span>hint</span>} className="chat">
          <p>body</p>
        </Panel>
        <Panel title="Filters" hideTitle titleId="filters-title">
          <p>fields</p>
        </Panel>
      </>,
    )
    const coach = screen.getByRole('region', { name: 'Coach' })
    expect(coach).toHaveClass('panel', 'chat')
    expect(coach.querySelector('.panel-header')).toHaveTextContent('Coachhint')
    const filters = screen.getByRole('region', { name: 'Filters' })
    expect(filters).toHaveAttribute('aria-labelledby', 'filters-title')
    expect(filters.querySelector('.panel-header')).toBeNull()
  })

  it('ChipButton is a chip button whose pressed state is aria-pressed', () => {
    render(
      <>
        <ChipButton pressed>On</ChipButton>
        <ChipButton className="ask">Ask</ChipButton>
      </>,
    )
    const on = screen.getByRole('button', { name: 'On' })
    expect(on).toHaveAttribute('class', 'chip')
    expect(on).toHaveAttribute('type', 'button')
    expect(on).toHaveAttribute('aria-pressed', 'true')
    const ask = screen.getByRole('button', { name: 'Ask' })
    expect(ask).toHaveAttribute('class', 'chip ask')
    expect(ask).not.toHaveAttribute('aria-pressed')
  })

  it('Segmented presses the chosen option and reports the pressed value', () => {
    const onChange = vi.fn()
    render(
      <Segmented
        label="Board view"
        className="extra"
        value="after"
        onChange={onChange}
        options={[
          { value: 'before', label: 'Before' },
          { value: 'after', label: 'After' },
          { value: 'never', label: 'Never', disabled: true },
        ]}
      />,
    )
    const group = screen.getByRole('group', { name: 'Board view' })
    expect(group).toHaveClass('segmented', 'extra')
    expect(screen.getByRole('button', { name: 'After' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Before' })).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Never' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Before' }))
    expect(onChange).toHaveBeenCalledWith('before')
  })

  it('Segmented as a nav is a navigation landmark, not a group', () => {
    render(<Segmented as="nav" label="Panels" value="a" onChange={() => {}} options={[{ value: 'a', label: 'A' }]} />)
    expect(screen.getByRole('navigation', { name: 'Panels' })).toHaveClass('segmented')
    expect(screen.queryByRole('group')).toBeNull()
  })
})
