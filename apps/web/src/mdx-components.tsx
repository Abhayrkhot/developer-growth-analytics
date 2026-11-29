import type { MDXComponents } from "mdx/types";
import type { ComponentProps } from "react";

import { BarChart } from "@/components/mdx/BarChart";
import { CodeBlock } from "@/components/mdx/CodeBlock";
import { Note } from "@/components/mdx/Note";

const components: MDXComponents = {
  BarChart,
  Note,
  pre: CodeBlock,
  table: (props: ComponentProps<"table">) => (
    <div className="table-wrap" role="region" aria-label="Table" tabIndex={0}>
      <table {...props} />
    </div>
  ),
};

export function useMDXComponents(): MDXComponents {
  return components;
}
