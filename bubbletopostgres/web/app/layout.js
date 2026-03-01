import './globals.css';
export const metadata = { title: 'BookLeaf Sync' };
export default function RootLayout({ children }) {
  return (
    <html lang="en"><body>
      <nav><a href="/">Orders</a><a href="/conflicts">Conflicts</a></nav>
      {children}
    </body></html>
  );
}
