import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700", "800"],
  variable: "--font-inter",
  display: "swap",
});

export const metadata: Metadata = {
  title: "My Spotify Stats — Music Recommender",
  description:
    "Explorador musical con arquitectura sonora, estadísticas históricas y diario de descubrimientos en Spotify.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es" className={`${inter.variable} dark`}>
      <body className="font-sans text-zinc-100 antialiased selection:bg-sky-400/25 selection:text-white">
        {children}
      </body>
    </html>
  );
}
