import type { ReactNode } from "react";

type PageLayoutVariant = "standard" | "cockpit";

const variantClasses: Record<PageLayoutVariant, string> = {
  // Widened from max-w-6xl (1152px) so standard pages use the available
  // horizontal space on wide monitors instead of leaving large dead margins.
  standard: "w-full max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 2xl:px-12",
  cockpit: "w-full max-w-[1920px] mx-auto px-4 sm:px-6 lg:px-10 2xl:px-14",
};

export default function PageLayout({ variant = "standard", children }: { variant?: PageLayoutVariant; children: ReactNode }) {
  return <div className={`flex w-full flex-col gap-8 ${variantClasses[variant]}`}>{children}</div>;
}
