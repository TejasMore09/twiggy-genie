import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, Geist } from "next/font/google";

import { Frame } from "@/components/frame";
import { PerUser } from "@/components/per-user";
import { SessionProvider } from "@/components/session";
import { firstPaintScript } from "@/lib/first-paint";
import "./globals.css";

// "latin-ext" holds the ₹ sign.
const geist = Geist({ variable: "--font-geist", subsets: ["latin", "latin-ext"] });
const bricolage = Bricolage_Grotesque({
  variable: "--font-bricolage",
  subsets: ["latin", "latin-ext"],
});

// Vercel sets this while it builds. A shared link needs the full address of its picture.
const host = process.env.VERCEL_PROJECT_PRODUCTION_URL;
const DESCRIPTION =
  "Tell Genie what you feel like eating. It checks every dish against your diet and allergies, and orders only after you say yes.";

export const metadata: Metadata = {
  metadataBase: new URL(host ? `https://${host}` : "http://localhost:3000"),
  title: { default: "Twiggy: order food by asking for it", template: "%s | Twiggy" },
  description: DESCRIPTION,
  openGraph: {
    type: "website",
    siteName: "Twiggy",
    title: "Twiggy: order food by asking for it",
    description: DESCRIPTION,
  },
  twitter: { card: "summary_large_image" },
  // Without this, an iPhone shows the email and the address on the account page as links.
  formatDetection: { email: false, address: false, telephone: false },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#fff9f2" },
    { media: "(prefers-color-scheme: dark)", color: "#1a1216" },
  ],
  // Lets the bottom bar keep clear of the line at the bottom of an iPhone.
  viewportFit: "cover",
  // On Android the page gets shorter when the keyboard opens, so the message stays visible.
  interactiveWidget: "resizes-content",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // The script changes attributes of <html> before React starts, which is what we want.
    <html
      lang="en-IN"
      suppressHydrationWarning
      className={`${geist.variable} ${bricolage.variable} antialiased`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: firstPaintScript }} />
      </head>
      <body>
        <SessionProvider>
          <PerUser>
            <Frame>{children}</Frame>
          </PerUser>
        </SessionProvider>
      </body>
    </html>
  );
}
