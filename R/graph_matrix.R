# Matrix-derived figures. All calculations use verified preprocessing outputs.

gm_kinds <- c("pca", "pearson", "rsd", "heatmap_six", "heatmap_mean")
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
    workbook <- file.path(source_dir, if (kind %in% c("pca", "pearson", "rsd"))
      "pro_centered.xlsx" else "pro_DE.xlsx")
    sheet <- if (kind %in% c("pca", "pearson", "rsd")) "Normalized_FC_Pval" else "All"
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
    sheet <- if (kind == "pca") "All_Filtered" else "Merged_Data"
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
  list(dir = source_dir, workbook = workbook, sheet = sheet,
       data = frame, ids = ids, genes = genes,
       samples = samples, groups = groups, case = case, control = control,
       intensity = intensity, normalized = normalized,
       fc_col = fc_col, p_col = p_col, thresholds = thresholds,
       tracked_files = tracked_files, tracked_hashes = source_hashes)
}

gm_read_settings <- function(path, kind, dataset) {
  raw <- utils::read.csv(path, check.names = FALSE,
                         stringsAsFactors = FALSE, fileEncoding = "UTF-8-BOM",
                         na.strings = character())
  if (!identical(names(raw), c("key", "value")) || anyDuplicated(raw$key) ||
      any(!nzchar(raw$key))) stop("Matrix settings need unique key,value rows")
  allowed <- c("title", "top_n", "dpi", "width_in", "height_in", "ellipse_level")
  if (length(setdiff(raw$key, allowed))) {
    stop("Unknown matrix settings: ", paste(setdiff(raw$key, allowed), collapse = ", "))
  }
  values <- stats::setNames(raw$value, raw$key)
  labels <- c(pca = "PCA", pearson = "Pearson correlation", rsd = "RSD",
              heatmap_six = "Differential six-sample heatmap",
              heatmap_mean = "Differential group-mean heatmap")
  defaults <- switch(kind,
    pca = c(5, 4.3), pearson = c(5, 4.5), rsd = c(5, 4.2),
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
       ellipse = number("ellipse_level", 0.85, 0.5, 0.99))
}

gm_pca <- function(source, settings) {
  mat <- gm_numeric(source$data, source$intensity, nonnegative = TRUE)
  case_idx <- which(source$groups == source$case)
  control_idx <- which(source$groups == source$control)
  retained <- rowSums(mat[, case_idx, drop = FALSE] > 0, na.rm = TRUE) >= 2L |
    rowSums(mat[, control_idx, drop = FALSE] > 0, na.rm = TRUE) >= 2L
  mat <- mat[retained, , drop = FALSE]
  if (nrow(mat) < 2L) stop("Too few features with two detected replicates for PCA")
  mat[!is.finite(mat) | mat <= 0] <- NA_real_
  mat <- log2(mat)
  row_mean <- rowMeans(mat, na.rm = TRUE)
  good <- is.finite(row_mean)
  mat <- mat[good, , drop = FALSE]
  row_mean <- row_mean[good]
  if (!nrow(mat)) stop("No finite log2 abundances for PCA")
  missing <- which(is.na(mat), arr.ind = TRUE)
  if (nrow(missing)) mat[missing] <- row_mean[missing[, 1L]]
  variance <- apply(mat, 1L, stats::sd)
  mat <- mat[is.finite(variance) & variance > 0, , drop = FALSE]
  if (nrow(mat) < 2L) stop("Too few variable features for PCA")
  pca <- stats::prcomp(t(mat), center = TRUE, scale. = TRUE)
  explained <- summary(pca)$importance[2L, 1:2] * 100
  data <- data.frame(sample = source$samples, group = source$groups,
                     PC1 = pca$x[, 1L], PC2 = pca$x[, 2L],
                     variance_pc1_percent = explained[[1L]],
                     variance_pc2_percent = explained[[2L]],
                     features_used = nrow(mat), check.names = FALSE)
  data$group <- factor(data$group, levels = c(source$case, source$control))
  colors <- stats::setNames(c("#2a78d6", "#e34948"),
                            c(source$case, source$control))
  # ggplot2's stat_ellipse declines to draw with exactly three replicates.
  # Draw the two-dimensional normal confidence contour explicitly instead.
  ellipse_data <- do.call(rbind, lapply(c(source$case, source$control), function(group) {
    xy <- as.matrix(data[data$group == group, c("PC1", "PC2")])
    decomposition <- eigen(stats::cov(xy), symmetric = TRUE)
    angle <- seq(0, 2 * pi, length.out = 121L)
    circle <- rbind(cos(angle), sin(angle))
    transform <- decomposition$vectors %*%
      diag(sqrt(pmax(decomposition$values, 0)), 2L)
    contour <- t(transform %*% circle) * sqrt(stats::qchisq(settings$ellipse, 2L))
    center <- colMeans(xy)
    data.frame(PC1 = contour[, 1L] + center[[1L]],
               PC2 = contour[, 2L] + center[[2L]], group = group)
  }))
  ellipse_data$group <- factor(ellipse_data$group,
                               levels = c(source$case, source$control))
  plot <- ggplot2::ggplot(data, ggplot2::aes(x = PC1, y = PC2,
                                             color = group, label = sample)) +
    ggplot2::geom_path(
      data = ellipse_data,
      ggplot2::aes(x = PC1, y = PC2, color = group, group = group),
      inherit.aes = FALSE, linewidth = 0.5) +
    ggplot2::geom_point(size = 3) +
    ggrepel::geom_text_repel(size = 3, max.overlaps = Inf, seed = 1) +
    ggplot2::scale_color_manual(values = colors) +
    ggplot2::labs(title = settings$title,
                  x = sprintf("PC1 (%.1f%%)", explained[[1L]]),
                  y = sprintf("PC2 (%.1f%%)", explained[[2L]]), color = "Group") +
    ggplot2::theme_minimal(base_size = 9) +
    ggplot2::theme(plot.title = ggplot2::element_text(face = "bold"),
                   panel.grid = ggplot2::element_line(color = "#e1e0d9"),
                   plot.background = ggplot2::element_rect(fill = "#fcfcfb", color = NA))
  list(plot = plot, data = data, features = nrow(mat), dropped = sum(retained) - nrow(mat))
}

gm_pearson <- function(source, settings) {
  mat <- gm_numeric(source$data, source$intensity, nonnegative = TRUE)
  correlation <- suppressWarnings(stats::cor(mat, method = "pearson",
                                            use = "pairwise.complete.obs"))
  if (any(!is.finite(correlation))) stop("Pearson matrix contains undefined sample correlations")
  indices <- expand.grid(row = seq_along(source$samples),
                         column = seq_along(source$samples))
  data <- data.frame(
    sample_y = source$samples[indices$row],
    sample_x = source$samples[indices$column],
    group_y = source$groups[indices$row],
    group_x = source$groups[indices$column],
    pearson_r = correlation[cbind(indices$row, indices$column)],
    complete_pairs = vapply(seq_len(nrow(indices)), function(i) {
      sum(is.finite(mat[, indices$row[[i]]]) &
            is.finite(mat[, indices$column[[i]]]))
    }, integer(1L)), check.names = FALSE)
  data$sample_x <- factor(data$sample_x, levels = source$samples)
  data$sample_y <- factor(data$sample_y, levels = rev(source$samples))
  mid <- mean(range(data$pearson_r))
  plot <- ggplot2::ggplot(data, ggplot2::aes(x = sample_x, y = sample_y,
                                             fill = pearson_r)) +
    ggplot2::geom_tile(color = "#D0D0D0", linewidth = 0.25) +
    ggplot2::geom_text(ggplot2::aes(label = sprintf("%.2f", pearson_r)),
                       size = 3) +
    ggplot2::scale_fill_gradient2(low = "#78B6C5", mid = "#F7F7F7",
                                  high = "#D89494", midpoint = mid) +
    ggplot2::coord_equal() +
    ggplot2::labs(title = settings$title, x = NULL, y = NULL, fill = "Pearson r") +
    ggplot2::theme_minimal(base_size = 9) +
    ggplot2::theme(panel.grid = ggplot2::element_blank(),
                   axis.text.x = ggplot2::element_text(angle = 90, hjust = 1),
                   plot.title = ggplot2::element_text(face = "bold"))
  list(plot = plot, data = data, features = nrow(mat), dropped = 0L)
}

gm_rsd <- function(source, settings) {
  mat <- gm_numeric(source$data, source$intensity, nonnegative = TRUE)
  groups <- c(source$case, source$control)
  rows <- lapply(groups, function(group) {
    cols <- which(source$groups == group)
    three <- mat[, cols, drop = FALSE]
    valid <- rowSums(is.finite(three) & three > 0) == 3L
    value <- rep(NA_real_, nrow(mat))
    if (any(valid)) {
      selected <- three[valid, , drop = FALSE]
      value[valid] <- apply(selected, 1L, stats::sd) / rowMeans(selected) * 100
    }
    data.frame(feature_id = source$ids, gene = source$genes,
               group = group, RSD_percent = value, check.names = FALSE)
  })
  data <- do.call(rbind, rows)
  data <- data[is.finite(data$RSD_percent), , drop = FALSE]
  if (!nrow(data) || !all(groups %in% data$group)) {
    stop("Both groups need complete positive triplicates for RSD")
  }
  data$group <- factor(data$group, levels = groups)
  colors <- stats::setNames(c("#2166AC", "#D6604D"), groups)
  annotation <- data.frame(
    group = factor(groups, levels = groups),
    label = vapply(groups, function(group) {
      values <- data$RSD_percent[data$group == group]
      sprintf("n=%d; median=%.2f%%", length(values), stats::median(values))
    }, character(1L)))
  ymax <- as.numeric(stats::quantile(data$RSD_percent, 0.98)) * 1.12
  plot <- ggplot2::ggplot(data, ggplot2::aes(x = group, y = RSD_percent, fill = group)) +
    ggplot2::geom_boxplot(width = 0.5, outlier.alpha = 0.2,
                          outlier.size = 0.5, color = "#444444") +
    ggplot2::facet_wrap(~ group, nrow = 1, scales = "free_x") +
    ggplot2::geom_label(data = annotation,
                        ggplot2::aes(x = group, y = ymax, label = label),
                        inherit.aes = FALSE, size = 3, fill = "white",
                        label.size = 0, alpha = 0.95) +
    ggplot2::scale_fill_manual(values = colors, guide = "none") +
    ggplot2::coord_cartesian(ylim = c(0, ymax * 1.05)) +
    ggplot2::labs(title = settings$title, x = NULL, y = "RSD (%)") +
    ggplot2::theme_classic(base_size = 9) +
    ggplot2::theme(plot.title = ggplot2::element_text(face = "bold"))
  list(plot = plot, data = data, features = length(unique(data$feature_id)),
       dropped = nrow(mat) * 2L - nrow(data))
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
    source_excel_row = chosen[table$column] + 1L,
    FC = fc[table$column], P_value = pv[table$column],
    sample_or_group = row_labels[table$row],
    source_value = source_values[cbind(table$row, table$column)],
    plot_value = values[cbind(table$row, table$column)],
    check.names = FALSE)
  heat <- pheatmap::pheatmap(
    display,
    main = settings$title,
    color = grDevices::colorRampPalette(c("blue", "white", "red"))(100),
    cluster_rows = row_cluster,
    cluster_cols = column_cluster,
    show_rownames = TRUE, show_colnames = TRUE,
    border_color = NA,
    cellwidth = 14,
    cellheight = if (kind == "heatmap_six") 24 else 30,
    fontsize_row = if (kind == "heatmap_six") 14 else 16,
    fontsize_col = 9,
    angle_col = if (kind == "heatmap_six") 90 else 270,
    silent = TRUE)
  gt <- heat$gtable
  if (kind == "heatmap_mean" && ncol(display) > 0L) {
    ord <- if (inherits(heat$tree_col, "hclust")) heat$tree_col$order else seq_len(ncol(display))
    marks <- regulation[ord]
    colors <- ifelse(marks == "Up", "#E69F00", "#009E73")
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
                     gp = grid::gpar(fontsize = 9, fontface = "bold",
                                     col = "#1F2937")))
    gt <- gtable::gtable_add_rows(gt, grid::unit(0.28, "inches"), pos = 5L)
    gt <- gtable::gtable_add_grob(gt, grob,
                                  t = 6L, l = 3L, b = 6L, r = 3L,
                                  name = "up_down_annotation")
  }
  list(gtable = gt, data = data, features = ncol(display),
       dropped = length(selected$rows) - ncol(display))
}

gm_make <- function(source, settings, kind) {
  switch(kind,
         pca = gm_pca(source, settings),
         pearson = gm_pearson(source, settings),
         rsd = gm_rsd(source, settings),
         heatmap_six = gm_heatmap(source, settings, kind),
         heatmap_mean = gm_heatmap(source, settings, kind))
}

gm_save <- function(result, settings, run_dir) {
  for (extension in c("pdf", "png")) {
    path <- file.path(run_dir, paste0("graph.", extension))
    if (file.exists(path)) stop("Refusing to overwrite graph output: ", path)
    if (!is.null(result$plot)) {
      ggplot2::ggsave(path, result$plot, width = settings$width,
                      height = settings$height, units = "in", dpi = settings$dpi)
    } else {
      if (extension == "pdf") {
        grDevices::pdf(path, width = settings$width, height = settings$height,
                       useDingbats = FALSE)
      } else {
        grDevices::png(path, width = settings$width, height = settings$height,
                       units = "in", res = settings$dpi)
      }
      tryCatch({
        grid::grid.newpage()
        grid::grid.draw(result$gtable)
      }, finally = grDevices::dev.off())
    }
  }
}