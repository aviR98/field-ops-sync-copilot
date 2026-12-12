import { ButtonHTMLAttributes, forwardRef } from "react";
import { cn } from "../../lib/utils.ts";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "success";
export type ButtonSize = "sm" | "md";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-zinc-900 text-white border border-zinc-900 hover:bg-zinc-800 shadow-xs disabled:bg-zinc-300 disabled:border-zinc-300",
  secondary:
    "bg-white text-zinc-800 border border-zinc-200/90 hover:bg-zinc-50 hover:border-zinc-300 shadow-xs disabled:text-zinc-400",
  ghost:
    "bg-transparent text-zinc-600 border border-transparent hover:bg-zinc-100 hover:text-zinc-900 disabled:text-zinc-300",
  danger:
    "bg-rose-600 text-white border border-rose-600 hover:bg-rose-700 shadow-xs disabled:opacity-50",
  success:
    "bg-emerald-600 text-white border border-emerald-600 hover:bg-emerald-700 shadow-xs disabled:opacity-50",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-7 px-2.5 text-xs rounded-md gap-1.5",
  md: "h-8 px-3 text-[13px] rounded-md gap-1.5",
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "secondary", size = "md", type = "button", ...props }, ref) => {
    return (
      <button
        ref={ref}
        type={type}
        className={cn(
          "inline-flex items-center justify-center font-medium transition-colors cursor-pointer whitespace-nowrap select-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/20 disabled:cursor-not-allowed",
          VARIANT_CLASSES[variant],
          SIZE_CLASSES[size],
          className
        )}
        {...props}
      />
    );
  }
);

Button.displayName = "Button";
