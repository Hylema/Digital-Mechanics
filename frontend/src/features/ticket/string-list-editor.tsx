"use client";

import { Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { useT } from "@/lib/use-t";

/** Редактируемый перечень строк (работы, запчасти): правка, удаление, добавление. */
export function StringListEditor({
  label,
  items,
  onChange,
  readOnly,
}: {
  label: string;
  items: string[];
  onChange: (items: string[]) => void;
  readOnly: boolean;
}) {
  const t = useT();
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center justify-between">
        <Label>{label}</Label>
        {!readOnly && (
          <Button type="button" variant="outline" size="sm" onClick={() => onChange([...items, ""])}>
            <Plus />
            {t("list.add")}
          </Button>
        )}
      </div>
      {items.map((item, index) => (
        <div key={index} className="flex items-start gap-1.5">
          <Textarea
            value={item}
            rows={1}
            readOnly={readOnly}
            onChange={(e) => onChange(items.map((it, i) => (i === index ? e.target.value : it)))}
            className="field-sizing-content min-h-10 resize-none text-base sm:text-sm"
          />
          {!readOnly && (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("list.remove")}
              className="h-10 w-10 shrink-0 text-muted-foreground"
              onClick={() => onChange(items.filter((_, i) => i !== index))}
            >
              <X />
            </Button>
          )}
        </div>
      ))}
    </div>
  );
}
