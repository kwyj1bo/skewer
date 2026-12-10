import Link from "next/link";
import { Nunito } from "next/font/google";

const nunito = Nunito({
  subsets: ["latin"],
  weight: ["700", "800"],
});

export default function Home() {
  return (
    <main
      className={`${nunito.className} page-rise-in relative overflow-hidden bg-[#182527]`}
    >
      <div className="mx-auto flex w-full max-w-[1250px] flex-col px-7 pb-12 pt-4 md:flex-row md:items-center md:justify-between md:px-16 md:pt-4">
        <div className="z-10 flex max-w-[370px] flex-col items-start">
          <h1 className="text-[68px] font-extrabold leading-[1.05] tracking-[-0.03em] text-[#f4f6f6] md:text-[68px]">
            Stalk
            <br />
            your
            <br />
            chess
            <br />
            opponents
          </h1>

          <p className="mt-6 font-sans text-base font-semibold leading-relaxed text-[#b9cfca]">
            Their openings, where they go wrong, how they handle the clock, and a board where you can play against the moves they really make.
          </p>

          <Link
            href="/scout"
            className="mt-10 inline-flex h-11 w-[350px] items-center justify-center rounded-full bg-[#1dd5a0] px-10 text-[30px] font-bold leading-none tracking-[-0.02em] text-[#07272e] transition-colors duration-200 hover:bg-[#17c592]"
          >
            Scout an opponent
          </Link>
        </div>

        <div className="pointer-events-none relative mt-10 h-[300px] w-full max-w-[900px] md:mt-0 md:h-[700px]">
          <div
            className="absolute inset-0 bg-contain bg-right bg-no-repeat"
            role="img"
            aria-label="Black and white king chess pieces"
            style={{ backgroundImage: "url('/chess-homepage.png')" }}
          />
        </div>
      </div>
    </main>
  );
}