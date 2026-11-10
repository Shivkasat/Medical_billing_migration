/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ivory: '#FAFAF8',
        forest: '#174B3B',
        ink: '#171918',
        sage: '#A7B8A8',
        deep: '#101A16',
        paper: '#F2F3EE',
        mist: '#E7ECE4',
        line: '#E4E6DF',
        muted: '#6B736D',
      },
      fontFamily: {
        display: ['"Instrument Serif"', 'Georgia', 'Times New Roman', 'serif'],
        sans: ['"Hanken Grotesk"', 'system-ui', '"Segoe UI"', 'Roboto', 'sans-serif'],
      },
      screens: {
        '3xl': '1700px',
      },
      boxShadow: {
        float: '0 1px 2px rgba(16,26,22,0.04), 0 24px 60px -20px rgba(16,26,22,0.22)',
        soft: '0 1px 2px rgba(16,26,22,0.05), 0 10px 30px -12px rgba(16,26,22,0.12)',
      },
      transitionTimingFunction: {
        premium: 'cubic-bezier(0.22, 1, 0.36, 1)',
      },
    },
  },
  plugins: [],
}
