# Matrix-derived figures. All calculations use verified preprocessing outputs.

gm_kinds <- c("heatmap_six", "heatmap_mean")
gm_datasets <- c("protein", "acetyl")

gm_numeric <- function(df, columns, nonnegative = FALSE) {
  missing <- setdiff(columns, names(df))
  if (length(missing)) stop("Missing graph source columns: ", paste(missing, collapse = ", "))
  values <- lapply(columns, function(column) {
    raw <- df[[column]]
    text <- trimws(as.character(raw))
    absent <- is.na(raw) | is.na(text) | text %in% c("", "NA", "N/A")
    number <- suppressWarnings(as.numeric(text))
    if (any(!absent & !is.finite(number))) {
      stop("Nonnumeric value in graph source column: ", column)
    }
    if (nonnegative && any(!is.na(number) & number < 0)) {
      stop("Negative value in graph source column: ", column)
    }
    number[absent] <- NA_real_
    number
  })
  names(values) <- columns
  as.matrix(as.data.frame(values, check.names = FALSE))
}

gm_read_source <- function(dataset, source_dir, kind) {
  if (!dataset %in% gm_datasets || !kind %in% gm_kinds) {
    stop("Unsupported graph dataset or kind")
  }
  source_dir <- normalizePath(source_dir, winslash = "/", mustWork = TRUE)
  if (dataset == "protein") {
    checked <- read_preprocess_run(source_dir)
    design_path <- file.path(source_dir, "sample-design.csv")
    if (!file.exists(design_path)) stop("Protein source is missing sample-design.csv")
    design <- utils::read.csv(design_path, check.names = FALSE,
                              stringsAsFactors = FALSE, fileEncoding = "UTF-8-BOM")
    if (!identical(names(design), c("column", "group")) || nrow(design) != 6L ||
        anyDuplicated(design$column)) {
      stop("Matrix figures currently require exactly six uniquely named protein samples")
    }
    analysis <- read_analysis_config(checked$analysis_path)
    case <- analysis$case_group
    control <- analysis$control_group
    if (sum(design$group == case) != 3L || sum(design$group == control) != 3L ||
        !all(design$group %in% c(case, control))) {
      stop("Matrix figures require three case and three control protein samples")
    }
    workbook <- file.path(source_dir, "pro_DE.xlsx")
    sheet <- "All"
    samples <- sub("^LFQ intensity[[:space:]]+", "", design$column,
                   ignore.case = TRUE)
    intensity <- design$column
    normalized <- paste0("Normalized ", samples)
    groups <- design$group
    id_col <- "Protein accession"
    fc_col <- sprintf("FC (%s/%s)", case, control)
    p_col <- "P-value"
    thresholds <- c(up = analysis$up_fc, down = analysis$down_fc,
                    p = analysis$p_threshold)
    tracked_files <- unique(c(checked$tracked_files, design_path))
  } else {
    checked <- read_acetyl_plot_source(source_dir)
    workbook <- file.path(source_dir, "ace_pro_merged.xlsx")
    sheet <- "Merged_Data"
    samples <- c("SCRaV_1", "SCRaV_2", "SCRaV_3", "Con_1", "Con_2", "Con_3")
    groups <- c(rep("SCRaV", 3L), rep("Con", 3L))
    case <- "SCRaV"
    control <- "Con"
    intensity <- paste0(samples, "_sum")
    normalized <- paste0("Corrected_", samples)
    id_col <- "ACE protein accession"
    fc_col <- "FC (Corrected)"
    p_col <- "P-value (Corrected)"
    thresholds <- c(up = 1.5, down = 0.667, p = 0.05)
    tracked_files <- checked$tracked_files
  }
  needed <- c(id_col, "Gene name", intensity, normalized, fc_col, p_col)
  frame <- as.data.frame(readxl::read_excel(
    workbook, sheet = sheet, .name_repair = "minimal"),
    check.names = FALSE, stringsAsFactors = FALSE)
  if (!nrow(frame) || length(setdiff(needed, names(frame))) ||
      anyDuplicated(names(frame))) {
    stop("Graph source workbook has missing columns, duplicate columns or no rows")
  }
  ids <- trimws(as.character(frame[[id_col]]))
  if (anyNA(ids) || any(!nzchar(ids))) stop("Missing feature identifiers in graph source")
  genes <- trimws(as.character(frame[["Gene name"]]))
  genes[is.na(genes) | !nzchar(genes)] <- ids[is.na(genes) | !nzchar(genes)]
  source_hashes <- unname(tools::md5sum(tracked_files))
  if (anyNA(source_hashes)) stop("Cannot hash graph source files")
  display_file <- file.path(source_dir, "sample-display.csv")
  if (file.exists(display_file)) {
    display <- utils::read.csv(display_file, check.names = FALSE, stringsAsFactors = FALSE,
                                fileEncoding = "UTF-8-BOM")
    if (!identical(names(display), c("canonical", "sample", "group")) ||
        anyDuplicated(display$canonical) || anyDuplicated(display$sample)) stop("Invalid display sample mapping")
    matched <- match(samples, display$canonical)
    if (anyNA(matched)) stop("Display mapping is missing source samples")
    case_labels <- unique(display$group[matched[groups == case]])
    control_labels <- unique(display$group[matched[groups == control]])
    if (length(case_labels) != 1L || length(control_labels) != 1L ||
        identical(case_labels, control_labels)) stop("Conflicting display group labels")
    samples <- display$sample[matched]
    groups <- display$group[matched]
    case <- case_labels[[1L]]
    control <- control_labels[[1L]]
  }
  list(dir = source_dir, workbook = workbook, sheet = sheet,
       data = frame, ids = ids, genes = genes,
       samples = samples, groups = groups, case = case, control = control,
       intensity = intensity, normalized = normalized,
       fc_col = fc_col, p_col = p_col, thresholds = thresholds,
       tracked_files = tracked_files, tracked_hashes = source_hashes)
}

gm_read_custom <- function(source_dir) {
  meta_path <- file.path(source_dir, "source.csv")
  matrix_path <- file.path(source_dir, "matrix.csv")
  design_path <- file.path(source_dir, "samples.csv")
  meta <- utils::read.csv(meta_path, check.names=FALSE, stringsAsFactors=FALSE,
                          fileEncoding="UTF-8-BOM", na.strings=character())
  meta <- stats::setNames(meta$value, meta$key)
  frame <- utils::read.csv(matrix_path, check.names=FALSE, stringsAsFactors=FALSE,
                           fileEncoding="UTF-8-BOM", colClasses="character", na.strings=character())
  design <- utils::read.csv(design_path, check.names=FALSE, stringsAsFactors=FALSE,
                            fileEncoding="UTF-8-BOM", colClasses="character", na.strings=character())
  tracked <- c(meta_path, matrix_path, design_path, meta[["file"]])
  list(dir=dirname(meta[["file"]]), workbook=meta[["file"]], sheet=meta[["sheet"]],
       data=frame, ids=frame$feature_id, genes=frame$gene,
       row_numbers=as.integer(frame$source_row), samples=design$sample,
       groups=design$group, case=meta[["case"]], control=meta[["control"]],
       intensity=design$column, normalized=design$column,
       fc_col="FC", p_col="P_value",
       thresholds=c(up=as.numeric(meta[["up"]]), down=as.numeric(meta[["down"]]), p=as.numeric(meta[["p"]])),
       tracked_files=tracked, tracked_hashes=unname(tools::md5sum(tracked)))
}

gm_read_settings <- function(path, kind, dataset) {
  if (!kind %in% gm_kinds) stop("Unsupported matrix graph kind")
  raw <- utils::read.csv(path, check.names = FALSE,
                         stringsAsFactors = FALSE, fileEncoding = "UTF-8-BOM",
                         na.strings = character())
  if (!identical(names(raw), c("key", "value")) || anyDuplicated(raw$key) ||
      any(!nzchar(raw$key))) stop("Matrix settings need unique key,value rows")
  allowed <- c("title", "top_n", "dpi", "width_in", "height_in",
               "font_size")
  if (length(setdiff(raw$key, allowed))) {
    stop("Unknown matrix settings: ", paste(setdiff(raw$key, allowed), collapse = ", "))
  }
  values <- stats::setNames(raw$value, raw$key)
  labels <- c(heatmap_six = "Differential six-sample heatmap",
              heatmap_mean = "Differential group-mean heatmap")
  defaults <- switch(kind,
    heatmap_six = c(22, 6), heatmap_mean = c(22, 6.5))
  number <- function(key, default, lower, upper, integer = FALSE) {
    value <- if (key %in% names(values)) suppressWarnings(as.numeric(values[[key]])) else default
    if (length(value) != 1L || !is.finite(value) || value < lower || value > upper ||
        (integer && value != as.integer(value))) {
      stop("Invalid matrix setting: ", key)
    }
    value
  }
  title <- if ("title" %in% names(values)) values[["title"]] else
    sprintf("%s — %s", if (dataset == "protein") "Proteome" else "Acetylome", labels[[kind]])
  list(title = title, top_n = as.integer(number("top_n", 25, 1, 100, TRUE)),
       dpi = as.integer(number("dpi", 300, 72, 600, TRUE)),
       width = number("width_in", defaults[[1L]], 2, 30),
       height = number("height_in", defaults[[2L]], 2, 30),
       font_size = number("font_size", 11, 6, 36))
}

gm_select_de <- function(source, top_n) {
  fc <- gm_numeric(source$data, source$fc_col)[, 1L]
  pv <- gm_numeric(source$data, source$p_col)[, 1L]
  valid <- is.finite(fc) & fc > 0 & is.finite(pv) & pv >= 0 &
    pv < source$thresholds[["p"]]
  up <- which(valid & fc >= source$thresholds[["up"]])
  down <- which(valid & fc <= source$thresholds[["down"]])
  up <- utils::head(up[order(-fc[up], pv[up], up)], top_n)
  down <- utils::head(down[order(fc[down], pv[down], down)], top_n)
  chosen <- c(up, down)
  if (!length(chosen)) stop("No differential features available for heatmap")
  list(rows = chosen, regulation = c(rep("Up", length(up)),
                                      rep("Down", length(down))),
       fc = fc[chosen], p = pv[chosen])
}

gm_heatmap <- function(source, settings, kind) {
  selected <- gm_select_de(source, settings$top_n)
  ordered <- c(which(source$groups == source$control),
               which(source$groups == source$case))
  sample_names <- source$samples[ordered]
  group_names <- source$groups[ordered]
  raw <- gm_numeric(source$data[selected$rows, , drop = FALSE],
                    source$normalized[ordered])
  labels <- make.unique(source$genes[selected$rows], sep = "_")
  if (kind == "heatmap_six") {
    display <- scale(t(raw))
    display <- as.matrix(display)
    good <- colSums(is.finite(display)) >= 2L
    if (!any(good)) stop("No variable differential features for six-sample heatmap")
    display <- display[, good, drop = FALSE]
    raw <- raw[good, , drop = FALSE]
    chosen <- selected$rows[good]
    labels <- labels[good]
    regulation <- selected$regulation[good]
    fc <- selected$fc[good]
    pv <- selected$p[good]
    rownames(display) <- sample_names
    colnames(display) <- labels
    row_cluster <- nrow(display) > 1L
    column_cluster <- ncol(display) > 1L
    row_labels <- sample_names
    values <- display
    source_values <- t(raw)
  } else {
    case_mean <- rowMeans(raw[, group_names == source$case, drop = FALSE],
                          na.rm = TRUE)
    control_mean <- rowMeans(raw[, group_names == source$control, drop = FALSE],
                             na.rm = TRUE)
    good <- is.finite(case_mean) & is.finite(control_mean)
    if (!any(good)) stop("No finite group means for heatmap")
    raw <- raw[good, , drop = FALSE]
    chosen <- selected$rows[good]
    labels <- labels[good]
    regulation <- selected$regulation[good]
    fc <- selected$fc[good]
    pv <- selected$p[good]
    display <- rbind(control_mean[good], case_mean[good])
    row_labels <- c(paste0(source$control, "_mean"),
                    paste0(source$case, "_mean"))
    rownames(display) <- row_labels
    colnames(display) <- labels
    row_cluster <- FALSE
    column_cluster <- ncol(display) > 1L
    values <- display
    source_values <- display
  }
  table <- expand.grid(row = seq_len(nrow(values)),
                       column = seq_len(ncol(values)))
  data <- data.frame(
    feature_id = source$ids[chosen[table$column]],
    gene = source$genes[chosen[table$column]],
    plot_label = labels[table$column],
    regulation = regulation[table$column],
    source_excel_row = if (is.null(source$row_numbers)) chosen[table$column] + 1L else source$row_numbers[chosen[table$column]],
    FC = fc[table$column], P_value = pv[table$column],
    sample_or_group = row_labels[table$row],
    source_value = source_values[cbind(table$row, table$column)],
    plot_value = values[cbind(table$row, table$column)],
    check.names = FALSE)
  heat <- gm_render_heatmap(display, settings, kind, row_cluster, column_cluster)
  gt <- heat$gtable
  if (ncol(display) > 0L) {
    ord <- if (inherits(heat$tree_col, "hclust")) heat$tree_col$order else seq_len(ncol(display))
    marks <- regulation[ord]
    colors <- if (paper_active()) ifelse(marks == "Up", "#D65F5F", "#4878D1") else ifelse(marks == "Up", "#E69F00", "#009E73")
    runs <- rle(marks)
    run_end <- cumsum(runs$lengths)
    run_start <- c(1L, utils::head(run_end, -1L) + 1L)
    run_x <- (run_start + run_end - 1L) / (2 * length(marks))
    grob <- grid::grobTree(
      grid::rectGrob(x = (seq_along(marks) - 0.5) / length(marks),
                     y = grid::unit(0.66, "npc"),
                     width = grid::unit(1 / length(marks), "npc"),
                     height = grid::unit(0.48, "npc"),
                     gp = grid::gpar(fill = colors, col = NA)),
      grid::textGrob(label = runs$values, x = run_x,
                     y = grid::unit(0.15, "npc"),
                     gp = grid::gpar(fontsize = 9 * settings$font_size / 11,
                                     fontface = "bold",
                                     col = "#1F2937")))
    gt <- gtable::gtable_add_rows(gt, grid::unit(0.28, "inches"), pos = 5L)
    gt <- gtable::gtable_add_grob(gt, grob,
                                  t = 6L, l = 3L, b = 6L, r = 3L,
                                  name = "up_down_annotation")
    if (kind == "heatmap_six") {
      # Reserve space for the annotation on shorter exports.
      matrix_row <- gt$layout$t[gt$layout$name == "matrix"]
      available <- grid::unit(1, "npc") - sum(gt$heights[-matrix_row]) -
        grid::unit(6, "bigpts")
      gt$heights[matrix_row] <- grid::unit.pmin(
        gt$heights[matrix_row], grid::unit.pmax(grid::unit(0, "inches"), available))
    }
  }
  list(gtable = gt, data = data, features = ncol(display),
       dropped = length(selected$rows) - ncol(display))
}

gm_make <- function(source, settings, kind) {
  if (!kind %in% gm_kinds) stop("Unsupported matrix graph kind")
  switch(kind,
         heatmap_six = gm_heatmap(source, settings, kind),
         heatmap_mean = gm_heatmap(source, settings, kind))
}

gm_save <- function(result, settings, run_dir) {
  for (extension in c("pdf", "png", "svg")) {
    path <- file.path(run_dir, paste0("graph.", extension))
    if (file.exists(path)) stop("Refusing to overwrite graph output: ", path)
    if (extension == "pdf") {
      grDevices::cairo_pdf(path, width = settings$width, height = settings$height, family=paper_family())
    } else if (extension == "svg") {
      grDevices::svg(path, width=settings$width, height=settings$height, family=paper_family())
    } else {
      grDevices::png(path, width = settings$width, height = settings$height,
                     units = "in", res = settings$dpi)
    }
    tryCatch({
      grid::grid.newpage()
      grid::grid.draw(paper_grob(result$gtable))
    }, finally = grDevices::dev.off())
  }
}

# Shared visual template; selection, scaling, clustering choices stay with the caller.
gm_render_heatmap <- function(display, settings, kind, row_cluster, column_cluster) {
  pheatmap::pheatmap(
    display,
    main = settings$title,
    fontsize = 10 * settings$font_size / 11,
    color = grDevices::colorRampPalette(c("blue", "white", "red"))(100),
    cluster_rows = row_cluster,
    cluster_cols = column_cluster,
    show_rownames = TRUE, show_colnames = TRUE,
    border_color = NA,
    cellwidth = if (paper_active() || isTRUE(settings$fit_cells)) NA else 14,
    cellheight = if (isTRUE(settings$fit_cells) && nrow(display)*24 > settings$height*72*0.7) NA else if (kind == "heatmap_six") 24 else 30,
    fontsize_row = (if (kind == "heatmap_six") 14 else 16) *
      settings$font_size / 11,
    fontsize_col = 9 * settings$font_size / 11,
    angle_col = if (kind == "heatmap_six") 90 else 270,
    silent = TRUE)
}
