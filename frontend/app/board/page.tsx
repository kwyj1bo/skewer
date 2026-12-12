import { Chess } from "chess.js";
import PlayBoard from "@/components/board/play-board";
import { fullFen } from "@/lib/chess";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

type Props = { searchParams: Promise<{ fen?: string; player?: string; name?: string; color?: string; tc?: string; scout?: string }> };

export default async function BoardPage({ searchParams }: Props) {
  const q = await searchParams;
  // A FEN from the URL is untrusted: an invalid one would crash the board.
  let fen = START;
  let badFen = false;
  if (q.fen) {
    try {
      fen = new Chess(fullFen(q.fen)).fen();
    } catch {
      badFen = true;
    }
  }
  const scoutId = q.scout && /^[0-9a-f-]{36}$/i.test(q.scout) ? q.scout : undefined;
  const playerId = Number(q.player);
  const color = q.color === "black" ? "black" : "white";
  const opponent = Number.isInteger(playerId) && playerId > 0
    ? { playerId, username: q.name ?? "Opponent", color: color as "white" | "black", timeClass: q.tc, scoutId }
    : undefined;
  return (
    <main className="mx-auto w-full max-w-[1250px] px-6 pb-16 md:px-12">
      <h1 className="mb-1 font-[family-name:var(--font-display)] text-3xl font-extrabold tracking-tight">
        {opponent ? `Practise against ${opponent.username}` : "Analysis board"}
      </h1>
      <p className="mb-6 text-sm text-muted">
        {opponent
          ? `They have ${color}. Choose "Play" and they answer with moves from their real games, weighted by how often they chose each one. After that, a bot trained on their games plays, making mistakes about as often as they do in each phase.`
          : "Move pieces for both sides. Stockfish runs on the server."}
      </p>
      {badFen && <p role="alert" className="mb-4 rounded-md bg-loss/10 px-3 py-2 text-sm text-loss">The position in the link is not a valid FEN, so the board starts from the initial position.</p>}
      <PlayBoard initialFen={fen} orientation={opponent ? (color === "white" ? "black" : "white") : "white"}
        opponent={opponent} startInPlayMode={!!opponent} assistant={{ scoutId }} />
    </main>
  );
}
