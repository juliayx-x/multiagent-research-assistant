import { splitCitations } from "../citations";

interface Props {
  text: string;
  sourceCount: number;
  selected: number | null;
  onSelect(n: number): void;
}

/** answer text with [n] markers shown as clickable chips (markers that match no source stay plain). */
export default function AnswerText({ text, sourceCount, selected, onSelect }: Props) {
  return (
    <p className="whitespace-pre-wrap leading-relaxed">
      {splitCitations(text).map((seg, i) => {
        if (seg.type === "text") return <span key={i}>{seg.text}</span>;
        if (seg.n < 1 || seg.n > sourceCount) return <span key={i}>[{seg.n}]</span>;
        return (
          <button
            key={i}
            onClick={() => onSelect(seg.n)}
            className={`mx-0.5 inline-block min-w-5 rounded-full px-1.5 align-baseline text-xs font-semibold ${
              selected === seg.n ? "bg-indigo-600 text-white" : "bg-indigo-100 text-indigo-700 hover:bg-indigo-200"
            }`}
          >
            {seg.n}
          </button>
        );
      })}
    </p>
  );
}
