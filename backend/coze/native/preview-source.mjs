import MarkdownIt from "markdown-it";
import hl from "highlight.js/lib/core";
import javascript from "highlight.js/lib/languages/javascript";hl.registerLanguage("javascript",javascript);
import typescript from "highlight.js/lib/languages/typescript";hl.registerLanguage("typescript",typescript);
import json from "highlight.js/lib/languages/json";hl.registerLanguage("json",json);
import python from "highlight.js/lib/languages/python";hl.registerLanguage("python",python);
import bash from "highlight.js/lib/languages/bash";hl.registerLanguage("bash",bash);
import css from "highlight.js/lib/languages/css";hl.registerLanguage("css",css);
import xml from "highlight.js/lib/languages/xml";hl.registerLanguage("xml",xml);
import yaml from "highlight.js/lib/languages/yaml";hl.registerLanguage("yaml",yaml);
import go from "highlight.js/lib/languages/go";hl.registerLanguage("go",go);
import sql from "highlight.js/lib/languages/sql";hl.registerLanguage("sql",sql);
const md=new MarkdownIt({html:false}).disable(["image","link","autolink"]);
export function render(source,ext){
 if(/^(md|markdown)$/.test(ext))return md.render(source);
 const lang=({mjs:"js",cjs:"js",sh:"bash",html:"xml"})[ext]||ext;
 return hl.getLanguage(lang)?hl.highlight(source,{language:lang,ignoreIllegals:true}).value:null;
}
