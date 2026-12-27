-- TRANSMUTE's own Pandoc filter (shipped with TRANSMUTE, never user-supplied).
--
-- It keeps a conversion to the one input file:
--   * images that are not part of the input (paths, URLs) are replaced by
--     their caption, so no writer reads another file or fetches a URL; images
--     carried by the input (DOCX/ODT/EPUB media, data: URIs) are kept;
--   * with transmute-images=embed (Markdown/HTML/TXT targets), kept images
--     become data: URIs so the output is one self-contained file;
--   * raw HTML that references resources (src=, <link>, <object>, <embed>) is
--     removed: the EPUB writer would otherwise fetch what it points to;
--   * metadata that makes writers read files (cover-image, css, ...) is removed;
--   * Markdown targets get plain Markdown: section <div>/<span> wrappers (EPUB
--     chapters, ids) and figures are unwrapped and image size attributes dropped, so
--     images stay ![alt](data:...) instead of raw <img> tags;
--   * an EPUB gets a title (EPUB requires one) and an HTML page a page title
--     when the input has none (transmute-title, the input's file name stem).
-- What was removed is counted on stderr as "transmute: removed N ...".

local FILE_METADATA = { "cover-image", "epub-cover-image", "css", "stylesheet", "epub-embedded-fonts",
                        "epub-fonts", "header-includes", "include-before", "include-after",
                        "bibliography", "csl", "citation-abbreviations", "reference-doc", "abstract-title" }

local removed = 0

local function raw_html_resource(el)
  if not el.format:match("^html") then return nil end
  local text = el.text:lower()
  if text:match("src%s*=") or text:match("<link") or text:match("<object") or text:match("<embed")
     or text:match("srcset%s*=") or text:match("url%s*%(") then
    removed = removed + 1
    return {}
  end
  return nil
end

function Pandoc(doc)
  local meta = doc.meta
  local embed = pandoc.utils.stringify(meta["transmute-images"] or "") == "embed"
  local target = pandoc.utils.stringify(meta["transmute-target"] or "")
  local fallback = pandoc.utils.stringify(meta["transmute-title"] or "")
  meta["transmute-images"], meta["transmute-target"], meta["transmute-title"] = nil, nil, nil
  for _, key in ipairs(FILE_METADATA) do meta[key] = nil end
  if fallback ~= "" and not meta.title then
    if target == "epub" then meta.title = pandoc.MetaInlines { pandoc.Str(fallback) } end
    if target == "html" and not meta.pagetitle then meta.pagetitle = pandoc.MetaString(fallback) end
  end
  doc.meta = meta

  if target == "markdown" then
    doc = doc:walk {
      Div = function(div) return div.content end,
      Span = function(span) return span.content end,
      Figure = function(fig) return fig.content end,  -- GFM would write raw <figure> HTML
    }
  end

  doc = doc:walk {
    Image = function(img)
      if target == "markdown" then img.attr = pandoc.Attr() end
      if img.src:match("^data:") then return img end
      local mime, contents = pandoc.mediabag.lookup(img.src)
      if contents then
        if embed then img.src = pandoc.mediabag.make_data_uri(mime, contents) end
        return img
      end
      removed = removed + 1
      return img.caption
    end,
    RawInline = raw_html_resource,
    RawBlock = raw_html_resource,
  }
  if removed > 0 then
    io.stderr:write("transmute: removed " .. removed .. " linked image(s)/resource(s) not part of the input\n")
  end
  return doc
end
