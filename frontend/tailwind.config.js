export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        primary: "var(--primary)",
        surface: "var(--surface)",
        secondary: "var(--secondary)",
      },
      fontFamily: {
        sans: [
          "Instrument Sans",
          "PingFang SC",
          "Microsoft YaHei",
          "sans-serif",
        ],
        mono: ["Red Hat Mono", "monospace"],
        display: ["Alata", "sans-serif"],
      },
    },
  },
  plugins: [],
};
