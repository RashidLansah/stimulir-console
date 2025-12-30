/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        primary: "#c9a07a",
        accent: {
          DEFAULT: "#FFC800",
          hover: "#FFB700",
        },
        gradient: "#f97316",
      },
    },
  },
  plugins: [],
}

