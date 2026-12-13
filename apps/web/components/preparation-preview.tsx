import Link from "next/link";
import { ArrowUpRight } from "lucide-react";

const POSITION = [
  ["♜", "", "♝", "♛", "♚", "♝", "", "♜"],
  ["♟", "♟", "♟", "♟", "", "♟", "♟", "♟"],
  ["", "", "♞", "", "", "♞", "", ""],
  ["", "", "", "", "♟", "", "", "♕"],
  ["", "", "♗", "", "♙", "", "", ""],
  ["", "", "", "", "", "", "", ""],
  ["♙", "♙", "♙", "♙", "", "♙", "♙", "♙"],
  ["♖", "♘", "♗", "", "♔", "", "♘", "♖"],
];
const FEN = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4";

export default function PreparationPreview() {
  return (
    <section className="prep-preview flex flex-col gap-4" aria-label="An example practice position">
      <div className="flex items-center justify-between gap-2">
        <span className="eyebrow">Turn knowledge into moves</span>
        <span className="text-xs text-muted">Illustrative position</span>
      </div>
      <div
        className="relative mx-auto grid aspect-square w-full max-w-[380px] grid-cols-8 grid-rows-8 overflow-hidden rounded-lg"
        role="img"
        aria-label="White to move after e4 e5 Qh5 Nc6 Bc4 Nf6; Qxf7 is checkmate"
      >
        {POSITION.flatMap((rank, row) =>
          rank.map((piece, col) => (
            <span
              key={`${row}-${col}`}
              className={`preview-square ${(row + col) % 2 ? "preview-dark" : "preview-light"} ${piece && piece.codePointAt(0)! < 0x265a ? "preview-white-piece" : "preview-black-piece"} ${row === 1 && col === 5 ? "preview-target" : ""}`}
            >
              {piece}
            </span>
          )),
        )}
      </div>
      <div className="flex items-center justify-between gap-4 border-t border-line pt-4">
        <div>
          <p className="text-sm font-semibold">An opening habit. A concrete response.</p>
          <p className="mt-1 text-sm text-muted">White to move. Find the finish.</p>
        </div>
        <Link
          href={`/board?${new URLSearchParams({ fen: FEN })}`}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-line text-mint hover:bg-raised"
          aria-label="Explore the example position"
        >
          <ArrowUpRight size={20} />
        </Link>
      </div>
    </section>
  );
}
