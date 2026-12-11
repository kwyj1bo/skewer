import PlayBoard from "@/components/board/play-board";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

type Props = { searchParams: Promise<{ fen?: string; player?: string; name?: string; color?: string; tc?: string; scout?: string }> };

export default async function BoardPage({ searchParams }: Props) {
  const q = await searchParams;
  const playerId = Number(q.player);
  const color = q.color === "black" ? "black" : "white";
  const opponent = Number.isInteger(playerId) && playerId > 0
    ? { playerId, username: q.name ?? "Opponent", color: color as "white" | "black", timeClass: q.tc }
    : undefined;
  return (
    <main className="page-rise-in mx-auto w-full max-w-[1250px] px-6 pb-16 md:px-12">
      <h1 className="mb-1 font-[family-name:var(--font-display)] text-3xl font-extrabold tracking-tight">
        {opponent ? `Practise against ${opponent.username}` : "Analysis board"}
      </h1>
      <p className="mb-6 text-sm text-[#8fb3aa]">
        {opponent
          ? `They have ${color}. Choose "Play" and they answer with moves from their real games, weighted by how often they chose each one. After that, a bot trained on their games plays, making mistakes about as often as they do in each phase.`
          : "Move pieces for both sides. Stockfish runs on the server."}
      </p>
      <PlayBoard initialFen={q.fen ?? START} orientation={opponent ? (color === "white" ? "black" : "white") : "white"}
        opponent={opponent} startInPlayMode={!!opponent} assistant={{ scoutId: q.scout }} />
    </main>
  );
}
