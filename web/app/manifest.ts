import type { MetadataRoute } from "next";

/** For a phone that puts Twiggy on its home screen. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Twiggy",
    short_name: "Twiggy",
    description: "Order food by asking Genie for it.",
    start_url: "/",
    display: "standalone",
    background_color: "#fff9f2",
    theme_color: "#fff9f2",
    icons: [
      { src: "/brand/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/brand/icon-512.png", sizes: "512x512", type: "image/png" },
      {
        src: "/brand/icon-maskable-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
    ],
  };
}
