/**
 * Button over `ui/button.css`. The variant picks the class (`btn`, `btn btn-primary`, …) and `type` defaults to
 * "button", so a button inside a form never submits it by accident. Everything else passes through to `<button>`.
 */

import { forwardRef, type ButtonHTMLAttributes } from 'react'

import { buttonClass, type ButtonVariant } from './cx'

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'default', type = 'button', className, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={buttonClass(variant, className)}
      {...rest}
    />
  )
})
