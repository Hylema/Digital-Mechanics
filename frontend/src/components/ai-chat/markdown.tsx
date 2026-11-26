import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { CITE_PREFIX } from "@/lib/citations";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/use-t";

/**
 * Рендер markdown в тексте агента: `код`, **жирный**, списки, ссылки,
 * блоки ```json ... ``` и таблицы (GFM). Стили — под токены дизайн-системы.
 * Ссылка «#cite-N» — сноска на источник: кнопка, по которой onCite открывает место на странице.
 */
export function Markdown({
  content,
  className,
  onCite,
}: {
  content: string;
  className?: string;
  onCite?: (number: number) => void;
}) {
  const t = useT();
  return (
    <div className={cn("markdown-body min-w-0 break-words", className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          p: ({ children }) => <p className="my-1.5 first:mt-0 last:mb-0 leading-relaxed">{children}</p>,
          a: ({ children, href }) => {
            if (onCite && href?.startsWith(CITE_PREFIX)) {
              const number = Number(href.slice(CITE_PREFIX.length));
              return (
                <button
                  type="button"
                  onClick={() => onCite(number)}
                  aria-label={t("sources.item", { n: number })}
                  className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-primary/10 px-1 align-[0.15em] font-mono text-[11px] font-semibold leading-none text-primary transition-colors hover:bg-primary/20"
                >
                  {number}
                </button>
              );
            }
            return (
              <a
                href={href}
                target="_blank"
                rel="noreferrer"
                className="text-primary underline underline-offset-2 hover:opacity-80"
              >
                {children}
              </a>
            );
          },
          ul: ({ children }) => <ul className="my-1.5 list-disc pl-5 space-y-1">{children}</ul>,
          ol: ({ children }) => <ol className="my-1.5 list-decimal pl-5 space-y-1">{children}</ol>,
          li: ({ children }) => <li className="leading-relaxed">{children}</li>,
          // Ключевые слова ответа (жирный в markdown) подсвечены: механик читает ответ за секунды.
          strong: ({ children }) => (
            <strong className="font-bold text-foreground">{children}</strong>
          ),
          em: ({ children }) => <em className="italic">{children}</em>,
          h1: ({ children }) => <h1 className="mb-1.5 mt-2 first:mt-0 text-sm font-semibold">{children}</h1>,
          h2: ({ children }) => <h2 className="mb-1.5 mt-2 first:mt-0 text-sm font-semibold">{children}</h2>,
          h3: ({ children }) => <h3 className="mb-1 mt-2 first:mt-0 text-xs font-semibold">{children}</h3>,
          blockquote: ({ children }) => (
            <blockquote className="my-1.5 border-l-2 border-border pl-3 text-muted-foreground">
              {children}
            </blockquote>
          ),
          hr: () => <hr className="my-2 border-border/60" />,
          code: ({ className: cls, children }) => {
            const raw = Array.isArray(children) ? children.join("") : String(children ?? "");
            const isBlock = /language-/.test(cls ?? "") || raw.includes("\n");
            if (isBlock) {
              return (
                <code className="block whitespace-pre overflow-x-auto rounded-md bg-muted px-2.5 py-2 font-mono text-[11px] leading-relaxed [scrollbar-width:thin]">
                  {children}
                </code>
              );
            }
            return (
              <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px]">{children}</code>
            );
          },
          pre: ({ children }) => <pre className="my-1.5 min-w-0">{children}</pre>,
          table: ({ children }) => (
            <div className="my-1.5 overflow-x-auto [scrollbar-width:thin]">
              <table className="w-full border-collapse text-[11px]">{children}</table>
            </div>
          ),
          th: ({ children }) => (
            <th className="border border-border/60 px-2 py-1 text-left font-semibold">{children}</th>
          ),
          td: ({ children }) => <td className="border border-border/60 px-2 py-1">{children}</td>,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
