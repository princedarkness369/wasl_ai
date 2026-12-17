interface QrCodeProps {
  value: string;
  size?: number;
  className?: string;
}

function cellsFromValue(value: string, grid: number): boolean[] {
  const cells: boolean[] = [];
  let seed = 0;
  for (let i = 0; i < value.length; i++) {
    seed = (seed * 31 + value.charCodeAt(i)) >>> 0;
  }
  for (let i = 0; i < grid * grid; i++) {
    seed = (seed * 1103515245 + 12345) >>> 0;
    cells.push(((seed >>> 16) & 1) === 1);
  }
  return cells;
}

function finderPattern(size: number): boolean[][] {
  const p: boolean[][] = [];
  for (let r = 0; r < size; r++) {
    const row: boolean[] = [];
    for (let c = 0; c < size; c++) {
      const border = r === 0 || r === size - 1 || c === 0 || c === size - 1;
      const core = r >= 2 && r <= size - 3 && c >= 2 && c <= size - 3;
      row.push(border || core);
    }
    p.push(row);
  }
  return p;
}

export function QrCode({ value, size = 160, className = '' }: QrCodeProps) {
  const grid = 25;
  const cell = size / grid;
  const cells = cellsFromValue(value, grid);
  const finder = finderPattern(7);
  const quiet = 2;

  const inFinderZone = (r: number, c: number) =>
    (r < 9 && c < 9) || (r < 9 && c >= grid - 9) || (r >= grid - 9 && c < 9);

  const rectFinder = (originR: number, originC: number) =>
    finder.flatMap((row, r) =>
      row
        .map((on, c) =>
          on ? (
            <rect
              key={`f-${originR}-${originC}-${r}-${c}`}
              x={(originC + c) * cell}
              y={(originR + r) * cell}
              width={cell}
              height={cell}
              fill="#0b111e"
            />
          ) : null
        )
    );

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      className={className}
      role="img"
      aria-label="Digital prescription verification QR matrix"
    >
      <rect width={size} height={size} fill="#e2e8f0" rx={8} />
      {cells.map((on, i) => {
        if (!on) return null;
        const r = Math.floor(i / grid);
        const c = i % grid;
        if (r < quiet || r >= grid - quiet || c < quiet || c >= grid - quiet) return null;
        if (inFinderZone(r, c)) return null;
        return (
          <rect
            key={i}
            x={c * cell}
            y={r * cell}
            width={cell}
            height={cell}
            fill="#0b111e"
          />
        );
      })}
      {rectFinder(2, 2)}
      {rectFinder(2, grid - 9)}
      {rectFinder(grid - 9, 2)}
      <rect x={size / 2 - 12} y={size / 2 - 12} width={24} height={24} rx={5} fill="#e2e8f0" />
      <rect x={size / 2 - 9} y={size / 2 - 9} width={18} height={18} rx={4} fill="#0d9488" />
    </svg>
  );
}
