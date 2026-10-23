# Joint proteome/acetylome graph models and reusable figure styles.
# Inputs are completed preprocessing workbooks. No source file is modified.

graph_joint_settings <- function(settings) {
  number <- function(key, default) {
    value <- if (key %in% names(settings)) settings[[key]] else default
    parsed <- suppressWarnings(as.numeric(value))
    if (length(parsed) != 1L || !is.finite(parsed)) {
      stop("Invalid numeric graph setting: ", key)
    }
    parsed
  }
  out <- list(
    up_fc = number("up_fc", 1.5),
    down_fc = number("down_fc", 0.667),
    p_threshold = number("p_threshold", 0.05),
    label_count = number("label_count", 3),
    font_size = number("font_size", 11)
  )
  if (out$up_fc <= 1 || out$down_fc <= 0 || out$down_fc >= 1 ||
      out$p_threshold <= 0 || out$p_threshold >= 1 ||
      out$label_count < 0 || out$label_count > 10 ||
      out$label_count != floor(out$label_count) ||
      out$font_size < 6 || out$font_size > 36) {
    stop("Graph thresholds must satisfy up_fc > 1, 0 < down_fc < 1, ",
         "0 < p_threshold < 1, label_count in 0..10 and font_size in 6..36")
  }
  out$title <- if ("title" %in% names(settings)) settings[["title"]] else ""
  out$width_in <- if ("width_in" %in% names(settings))
    number("width_in", NA_real_) else NA_real_
  out$height_in <- if ("height_in" %in% names(settings))
    number("height_in", NA_real_) else NA_real_
  out$dpi <- if ("dpi" %in% names(settings)) number("dpi", 300) else 300
  if ((!is.na(out$width_in) && (out$width_in < 2 || out$width_in > 30)) ||
      (!is.na(out$height_in) && (out$height_in < 2 || out$height_in > 30)) ||
      out$dpi < 72 || out$dpi > 1200 || out$dpi != floor(out$dpi)) {
    stop("Invalid joint graph size or DPI")
  }
  out
}

graph_joint_font_size <- function(settings) {
  if (is.null(settings$font_size)) 11 else settings$font_size
}

graph_joint_keys <- function(values) {
  keys <- trimws(as.character(values))
  keys[is.na(keys) | keys %in% c("", "NA", "N/A")] <- NA_character_
  keys
}

graph_joint_unique <- function(values) {
  unique(stats::na.omit(graph_joint_keys(values)))
}

graph_joint_require <- function(data, columns, source) {
  missing <- setdiff(columns, names(data))
  if (length(missing)) {
    stop(source, " is missing columns: ", paste(missing, collapse = ", "))
  }
}

graph_joint_read <- function(protein_dir, acetyl_dir) {
  pro_centered <- readxl::read_excel(
    file.path(protein_dir, "pro_centered.xlsx"),
    sheet = "Normalized_FC_Pval", .name_repair = "minimal")
  pro_de <- readxl::read_excel(
    file.path(protein_dir, "pro_DE.xlsx"),
    sheet = "All", .name_repair = "minimal")
  ace_all <- readxl::read_excel(
    file.path(acetyl_dir, "ace_pro_merged.xlsx"),
    sheet = "Merged_Data", .name_repair = "minimal")
  lfq <- paste("LFQ intensity", c(
    "SCRaV_1", "SCRaV_2", "SCRaV_3", "Con_1", "Con_2", "Con_3"))
  design_file <- file.path(protein_dir, "sample-design.csv")
  analysis_file <- file.path(protein_dir, "analysis.csv")
  if (file.exists(design_file) && file.exists(analysis_file)) {
    design <- utils::read.csv(design_file, check.names = FALSE, stringsAsFactors = FALSE,
                               fileEncoding = "UTF-8-BOM")
    params <- utils::read.csv(analysis_file, stringsAsFactors = FALSE, fileEncoding = "UTF-8-BOM")
    values <- stats::setNames(as.character(params$value), params$key)
    if (nrow(design) != 6L || sum(design$group == values[["case_group"]]) != 3L ||
        sum(design$group == values[["control_group"]]) != 3L) stop("Joint graphs require three samples per group")
    lfq <- design$column
    fc_name <- sprintf("FC (%s/%s)", values[["case_group"]], values[["control_group"]])
    if (fc_name %in% names(pro_de)) names(pro_de)[names(pro_de) == fc_name] <- "FC (SCRaV/Con)"
  }
  graph_joint_require(pro_centered,
                      c("Protein accession", "Gene name"), "pro_centered.xlsx")
  graph_joint_require(pro_de,
                      c("Protein accession", "Gene name", lfq,
                        "FC (SCRaV/Con)", "P-value"), "pro_DE.xlsx/All")
  graph_joint_require(ace_all,
                      c("ACE protein accession", "Gene name",
                        "FC (Corrected)", "P-value (Corrected)"),
                      "ace_pro_merged.xlsx/Merged_Data")
  list(pro_centered = pro_centered, pro_de = pro_de, ace_all = ace_all,
       lfq = lfq)
}

graph_joint_pro_representative <- function(pro, lfq) {
  genes <- graph_joint_keys(pro[["Gene name"]])
  valid <- which(!is.na(genes))
  if (!length(valid)) stop("No annotated proteome genes in pro_DE.xlsx/All")
  signal <- vapply(lfq, function(column) {
    values <- suppressWarnings(as.numeric(pro[[column]]))
    values[!is.finite(values)] <- 0
    values
  }, numeric(nrow(pro)))
  total <- rowSums(signal)
  groups <- split(valid, genes[valid])
  chosen <- vapply(groups, function(rows) {
    rows[[which.max(total[rows])]]
  }, integer(1))
  out <- data.frame(
    gene = names(chosen),
    pro_accession = as.character(pro[["Protein accession"]][chosen]),
    pro_fc = suppressWarnings(as.numeric(pro[["FC (SCRaV/Con)"]][chosen])),
    pro_p = suppressWarnings(as.numeric(pro[["P-value"]][chosen])),
    pro_lfq_total = total[chosen],
    pro_excel_row = chosen + 1L,
    stringsAsFactors = FALSE)
  rownames(out) <- NULL
  out
}

graph_joint_ace_genes <- function(ace) {
  genes <- graph_joint_keys(ace[["Gene name"]])
  valid <- which(!is.na(genes))
  if (!length(valid)) stop("No annotated acetylome genes in Merged_Data")
  if (anyDuplicated(genes[valid])) {
    stop("Merged_Data has duplicate gene rows; expected one row per gene")
  }
  out <- data.frame(
    gene = genes[valid],
    ace_accession = as.character(ace[["ACE protein accession"]][valid]),
    ace_fc = suppressWarnings(as.numeric(ace[["FC (Corrected)"]][valid])),
    ace_p = suppressWarnings(as.numeric(ace[["P-value (Corrected)"]][valid])),
    stringsAsFactors = FALSE)
  rownames(out) <- NULL
  out
}

graph_joint_status <- function(fc, p, settings) {
  value <- rep("Not DE", length(fc))
  valid <- is.finite(fc) & is.finite(p) & p >= 0 &
    p < settings$p_threshold
  value[valid & fc >= settings$up_fc] <- "Up"
  value[valid & fc > 0 & fc <= settings$down_fc] <- "Down"
  value
}

graph_joint_shared <- function(inputs, settings) {
  pro <- graph_joint_pro_representative(inputs$pro_de, inputs$lfq)
  ace <- graph_joint_ace_genes(inputs$ace_all)
  joint <- merge(pro, ace, by = "gene", all = FALSE, sort = TRUE)
  joint$pro_status <- graph_joint_status(joint$pro_fc, joint$pro_p, settings)
  joint$ace_status <- graph_joint_status(joint$ace_fc, joint$ace_p, settings)
  list(pro = pro, pro_rows = inputs$pro_de, ace = ace, joint = joint)
}

graph_joint_summary <- function(values) {
  data.frame(metric = names(values), value = as.character(unname(values)),
             stringsAsFactors = FALSE)
}

graph_joint_venn_plot <- function(counts, title, font_size = 11) {
  if (!all(c("panel", "pro_total", "ace_total", "overlap") %in% names(counts))) {
    stop("Incomplete Venn count table")
  }
  circles <- list()
  labels <- list()
  numbers <- list()
  theta <- seq(0, 2 * pi, length.out = 241L)
  for (i in seq_len(nrow(counts))) {
    row <- counts[i, , drop = FALSE]
    a <- as.integer(row$pro_total)
    b <- as.integer(row$ace_total)
    both <- as.integer(row$overlap)
    if (any(c(a, b, both) < 0) || both > min(a, b)) {
      stop("Inconsistent Venn counts")
    }
    top <- max(a, b, 1L)
    ra <- max(0.30, 0.70 * sqrt(a / top))
    rb <- max(0.30, 0.70 * sqrt(b / top))
    distance <- if (both == 0L) {
      ra + rb + 0.10
    } else {
      max(abs(ra - rb) + 0.08, min(0.55, ra + rb - 0.08))
    }
    ca <- -distance / 2
    cb <- distance / 2
    panel <- as.character(row$panel)
    circles[[length(circles) + 1L]] <- data.frame(
      panel = panel, set = "Proteomics",
      x = ca + ra * cos(theta), y = ra * sin(theta))
    circles[[length(circles) + 1L]] <- data.frame(
      panel = panel, set = "Acetylomics",
      x = cb + rb * cos(theta), y = rb * sin(theta))
    numbers[[i]] <- data.frame(
      panel = panel,
      x = c(ca - 0.50 * ra, (ca + cb) / 2, cb + 0.50 * rb),
      y = c(0, 0.04, 0),
      label = as.character(c(a - both, both, b - both)))
    labels[[i]] <- data.frame(
      panel = panel,
      x = c(ca - 0.25 * ra, cb + 0.25 * rb),
      y = c(-0.98, -0.98),
      label = c(paste0("Proteomics\n(", a, ")"),
                paste0("Acetylomics\n(", b, ")")))
  }
  circles <- do.call(rbind, circles)
  labels <- do.call(rbind, labels)
  numbers <- do.call(rbind, numbers)
  levels <- as.character(counts$panel)
  circles$panel <- factor(circles$panel, levels = levels)
  labels$panel <- factor(labels$panel, levels = levels)
  numbers$panel <- factor(numbers$panel, levels = levels)
  ggplot2::ggplot() +
    ggplot2::geom_polygon(
      data = circles,
      ggplot2::aes(x = x, y = y,
                   group = interaction(panel, set), fill = set),
      alpha = 0.65, colour = NA) +
    ggplot2::geom_text(
      data = numbers,
      ggplot2::aes(x = x, y = y, label = label),
      size = 4.8 * font_size / 11, colour = "#202020") +
    ggplot2::geom_text(
      data = labels,
      ggplot2::aes(x = x, y = y, label = label),
      size = 3.4 * font_size / 11, lineheight = 0.95,
      colour = "#333333") +
    ggplot2::facet_wrap(~panel, nrow = 1) +
    ggplot2::scale_fill_manual(
      values = c(Proteomics = "#4B78CA", Acetylomics = "#E36F73")) +
    ggplot2::coord_fixed(xlim = c(-1.65, 1.65), ylim = c(-1.25, 1.05),
                         clip = "off") +
    ggplot2::labs(title = title) +
    ggplot2::theme_void(base_family = "Arial", base_size = font_size) +
    ggplot2::theme(
      plot.title = ggplot2::element_text(hjust = 0.5, face = "bold",
                                         size = 16 * font_size / 11),
      strip.text = ggplot2::element_text(face = "bold",
                                         size = 12 * font_size / 11),
      legend.position = "none",
      plot.margin = ggplot2::margin(18, 18, 14, 18))
}

graph_joint_nine_quadrant <- function(shared, settings) {
  font_size <- graph_joint_font_size(settings)
  data <- shared$joint
  usable <- is.finite(data$pro_fc) & data$pro_fc > 0 &
    is.finite(data$ace_fc) & data$ace_fc > 0
  data <- data[usable, , drop = FALSE]
  if (nrow(data) < 2L) {
    stop("Nine-quadrant plot needs at least two genes with positive FC in both omics")
  }
  data$log2_pro_fc <- log2(data$pro_fc)
  data$log2_ace_fc <- log2(data$ace_fc)
  state <- function(fc) {
    ifelse(fc >= settings$up_fc, "Up",
           ifelse(fc <= settings$down_fc, "Down", "Mid"))
  }
  data$pro_state <- state(data$pro_fc)
  data$ace_state <- state(data$ace_fc)
  data$quadrant <- paste(data$pro_state, data$ace_state, sep = "_")
  data$label <- ""
  if (settings$label_count > 0L) {
    groups <- split(seq_len(nrow(data)), data$quadrant)
    for (rows in groups) {
      pro_state <- data$pro_state[rows[1L]]
      ace_state <- data$ace_state[rows[1L]]
      chosen <- integer()
      if (pro_state != "Mid") {
        eligible <- rows[is.finite(data$pro_p[rows]) &
                         data$pro_p[rows] >= 0 &
                         data$pro_p[rows] < settings$p_threshold]
        ordered <- eligible[order(
          if (pro_state == "Up") -data$log2_pro_fc[eligible]
          else data$log2_pro_fc[eligible], data$gene[eligible])]
        chosen <- c(chosen, head(ordered, as.integer(settings$label_count)))
      }
      if (ace_state != "Mid") {
        eligible <- rows[is.finite(data$ace_p[rows]) &
                         data$ace_p[rows] >= 0 &
                         data$ace_p[rows] < settings$p_threshold]
        ordered <- eligible[order(
          if (ace_state == "Up") -data$log2_ace_fc[eligible]
          else data$log2_ace_fc[eligible], data$gene[eligible])]
        chosen <- c(chosen, head(ordered, as.integer(settings$label_count)))
      }
      chosen <- unique(chosen)
      data$label[chosen] <- data$gene[chosen]
    }
  }
  r <- stats::cor(data$log2_pro_fc, data$log2_ace_fc)
  colors <- c(
    Up_Up = "#FF9999", Up_Mid = "#FFFF99", Up_Down = "#99CCFF",
    Mid_Up = "#CC99FF", Mid_Mid = "#BBBBBB", Mid_Down = "#FFCC99",
    Down_Up = "#99FF99", Down_Mid = "#99FFCC", Down_Down = "#FF9966")
  plot <- ggplot2::ggplot(
    data, ggplot2::aes(x = log2_ace_fc, y = log2_pro_fc,
                       colour = quadrant)) +
    ggplot2::geom_hline(yintercept = log2(c(settings$down_fc, settings$up_fc)),
                        linetype = "dashed", linewidth = 0.4) +
    ggplot2::geom_vline(xintercept = log2(c(settings$down_fc, settings$up_fc)),
                        linetype = "dashed", linewidth = 0.4) +
    ggplot2::geom_point(size = 1.3, alpha = 0.72) +
    ggplot2::scale_colour_manual(values = colors, drop = FALSE) +
    ggplot2::labs(
      title = "Proteomics vs Acetylomics: nine quadrants",
      subtitle = sprintf("Pearson r = %.3f  |  Shared plotted genes = %d",
                         r, nrow(data)),
      x = "log2(acetylation corrected FC)",
      y = "log2(protein FC)", colour = "Protein_Acetyl") +
    ggplot2::theme_bw(base_family = "Arial",
                      base_size = 10 * font_size / 11) +
    ggplot2::theme(panel.grid.minor = ggplot2::element_blank(),
                   plot.title = ggplot2::element_text(face = "bold"))
  if (any(nzchar(data$label))) {
    if (requireNamespace("ggrepel", quietly = TRUE)) {
      plot <- plot + ggrepel::geom_text_repel(
        data = data[nzchar(data$label), , drop = FALSE],
        ggplot2::aes(label = label), size = 2.6 * font_size / 11,
        colour = "#263238",
        max.overlaps = Inf, box.padding = 0.3, seed = 17,
        show.legend = FALSE)
    } else {
      plot <- plot + ggplot2::geom_text(
        data = data[nzchar(data$label), , drop = FALSE],
        ggplot2::aes(label = label), size = 2.6 * font_size / 11,
        colour = "#263238",
        vjust = -0.5, check_overlap = TRUE, show.legend = FALSE)
    }
  }
  values <- c(plotted_genes = nrow(data), labeled_genes = sum(nzchar(data$label)),
              pearson_log2_fc = r,
              stats::setNames(
                vapply(names(colors), function(x) sum(data$quadrant == x),
                       integer(1)),
                paste0("quadrant_", names(colors))))
  list(data = data, summary = graph_joint_summary(values),
       plot = plot, width = 8.5, height = 7.5)
}

graph_joint_gene_venn <- function(inputs, settings) {
  pro <- graph_joint_unique(inputs$pro_centered[["Gene name"]])
  ace <- graph_joint_unique(inputs$ace_all[["Gene name"]])
  genes <- sort(union(pro, ace))
  data <- data.frame(
    gene = genes,
    in_proteomics = genes %in% pro,
    in_acetylomics = genes %in% ace,
    stringsAsFactors = FALSE)
  counts <- data.frame(
    panel = "All identified genes",
    pro_total = length(pro), ace_total = length(ace),
    overlap = length(intersect(pro, ace)))
  values <- c(proteomics_genes = counts$pro_total,
              acetylomics_genes = counts$ace_total,
              shared_genes = counts$overlap,
              proteomics_only = counts$pro_total - counts$overlap,
              acetylomics_only = counts$ace_total - counts$overlap)
  list(data = data, summary = graph_joint_summary(values),
       plot = graph_joint_venn_plot(counts,
                 "Proteomics vs Acetylomics: identified genes",
                 graph_joint_font_size(settings)),
       width = 6.8, height = 5.0)
}

graph_joint_manifest <- function(path) {
  table <- utils::read.delim(path, sep = "\t", header = TRUE,
                             stringsAsFactors = FALSE, check.names = FALSE,
                             fileEncoding = "UTF-8-BOM")
  if (!identical(names(table), c("key", "value")) ||
      anyDuplicated(table$key)) {
    stop("Invalid run_info.tsv: ", path)
  }
  values <- stats::setNames(as.character(table$value), table$key)
  if (exists("module_resolve_values", mode = "function")) values <- module_resolve_values(values)
  values
}

graph_joint_ace_raw <- function(acetyl_dir) {
  info <- graph_joint_manifest(file.path(acetyl_dir, "run_info.tsv"))
  path <- info[["ace_input"]]
  expected <- info[["ace_md5"]]
  if (is.null(path) || !file.exists(path)) {
    stop("Composition chart needs the original acetylation input referenced by ",
         "the acetyl preprocessing run")
  }
  actual <- unname(tools::md5sum(path))
  if (!identical(tolower(actual), tolower(expected))) {
    stop("Original acetylation input changed since preprocessing")
  }
  raw <- readxl::read_excel(path, sheet = 1L, skip = 1L,
                            .name_repair = "minimal")
  graph_joint_require(raw, "Protein accession", "original acetylation input")
  raw
}

graph_joint_composition <- function(inputs, acetyl_dir, settings) {
  font_size <- graph_joint_font_size(settings)
  pro <- inputs$pro_centered
  ace <- inputs$ace_all
  ace_raw <- graph_joint_ace_raw(acetyl_dir)
  ace_sites <- graph_joint_keys(ace_raw[["Protein accession"]])
  data <- data.frame(
    category = rep(c("Total entries", "Unique proteins", "Unique genes"), 2L),
    omics = rep(c("Proteomics", "Acetylomics"), each = 3L),
    count = c(
      nrow(pro),
      length(graph_joint_unique(pro[["Protein accession"]])),
      length(graph_joint_unique(pro[["Gene name"]])),
      sum(!is.na(ace_sites)),
      length(unique(stats::na.omit(ace_sites))),
      length(graph_joint_unique(ace[["Gene name"]]))),
    stringsAsFactors = FALSE)
  data$category <- factor(data$category,
                          levels = c("Total entries", "Unique proteins",
                                     "Unique genes"))
  plot <- ggplot2::ggplot(
    data, ggplot2::aes(x = category, y = count, fill = omics)) +
    ggplot2::geom_col(position = ggplot2::position_dodge(width = 0.75),
                      width = 0.68) +
    ggplot2::geom_text(ggplot2::aes(label = format(count, big.mark = ",")),
                       position = ggplot2::position_dodge(width = 0.75),
                       vjust = -0.3, size = 3.7 * font_size / 11) +
    ggplot2::scale_fill_manual(values = c(
      Proteomics = "#78A6D6", Acetylomics = "#E9696B")) +
    ggplot2::scale_y_continuous(expand = ggplot2::expansion(mult = c(0, 0.15))) +
    ggplot2::labs(title = "Proteomics vs Acetylomics: dataset composition",
                  x = NULL, y = "Count", fill = NULL) +
    ggplot2::theme_classic(base_family = "Arial", base_size = font_size) +
    ggplot2::theme(plot.title = ggplot2::element_text(
      hjust = 0.5, face = "bold"), legend.position = "top")
  values <- stats::setNames(data$count,
                             paste(tolower(data$omics),
                                   gsub(" ", "_", tolower(as.character(data$category))),
                                   sep = "_"))
  list(data = data, summary = graph_joint_summary(values),
       plot = plot, width = 7.2, height = 5.1)
}

graph_joint_de_sets <- function(shared, settings) {
  rows <- shared$pro_rows
  genes <- graph_joint_keys(rows[["Gene name"]])
  row_status <- graph_joint_status(
    suppressWarnings(as.numeric(rows[["FC (SCRaV/Con)"]])),
    suppressWarnings(as.numeric(rows[["P-value"]])), settings)
  by_gene <- split(which(!is.na(genes)), genes[!is.na(genes)])
  # A gene is DE if any analysis-ready protein row is DE. If opposite
  # directions occur for one gene, use the DE row with the lowest P value,
  # then largest absolute log2 FC, then original row order.
  pro_status <- vapply(by_gene, function(indices) {
    classes <- row_status[indices]
    significant <- indices[classes %in% c("Up", "Down")]
    if (!length(significant)) return("Not DE")
    p <- suppressWarnings(as.numeric(rows[["P-value"]][significant]))
    fc <- suppressWarnings(as.numeric(rows[["FC (SCRaV/Con)"]][significant]))
    chosen <- significant[order(p, -abs(log2(fc)), significant)[[1L]]]
    row_status[[chosen]]
  }, character(1))
  pro <- data.frame(gene = names(pro_status),
                    status = unname(pro_status),
                    stringsAsFactors = FALSE)
  ace <- shared$ace
  ace$status <- graph_joint_status(ace$ace_fc, ace$ace_p, settings)
  list(
    pro_up = pro$gene[pro$status == "Up"],
    pro_down = pro$gene[pro$status == "Down"],
    ace_up = ace$gene[ace$status == "Up"],
    ace_down = ace$gene[ace$status == "Down"],
    pro = pro, ace = ace)
}

graph_joint_de_bar <- function(shared, settings) {
  font_size <- graph_joint_font_size(settings)
  sets <- graph_joint_de_sets(shared, settings)
  data <- data.frame(
    omics = rep(c("Proteomics", "Acetylomics (corrected)"), each = 2L),
    regulation = rep(c("Up-regulated", "Down-regulated"), 2L),
    count = c(length(sets$pro_up), length(sets$pro_down),
              length(sets$ace_up), length(sets$ace_down)),
    stringsAsFactors = FALSE)
  data$omics <- factor(data$omics,
                       levels = c("Proteomics", "Acetylomics (corrected)"))
  data$regulation <- factor(data$regulation,
                            levels = c("Up-regulated", "Down-regulated"))
  plot <- ggplot2::ggplot(
    data, ggplot2::aes(x = omics, y = count, fill = regulation)) +
    ggplot2::geom_col(position = ggplot2::position_dodge(width = 0.76),
                      width = 0.66) +
    ggplot2::geom_text(ggplot2::aes(label = count),
                       position = ggplot2::position_dodge(width = 0.76),
                       vjust = -0.25, size = 5 * font_size / 11,
                       fontface = "bold",
                       colour = "#4B5A52") +
    ggplot2::scale_y_continuous(expand = ggplot2::expansion(mult = c(0, 0.12))) +
    ggplot2::scale_fill_manual(values = c(
      "Up-regulated" = "#8FBFA4", "Down-regulated" = "#C9E1CF")) +
    ggplot2::labs(title = "Differential genes", x = NULL,
                  y = "Number of genes", fill = NULL) +
    ggplot2::theme_classic(base_family = "Arial",
                           base_size = 13 * font_size / 11) +
    ggplot2::theme(plot.title = ggplot2::element_text(
      hjust = 0.5, face = "bold"), legend.position = "top")
  values <- c(protein_up = length(sets$pro_up),
              protein_down = length(sets$pro_down),
              acetyl_up = length(sets$ace_up),
              acetyl_down = length(sets$ace_down))
  list(data = data, summary = graph_joint_summary(values),
       plot = plot, width = 8.5, height = 7.4)
}

graph_joint_de_venn <- function(shared, settings) {
  sets <- graph_joint_de_sets(shared, settings)
  pro_all <- union(sets$pro_up, sets$pro_down)
  ace_all <- union(sets$ace_up, sets$ace_down)
  counts <- data.frame(
    panel = c("Up-regulated", "Down-regulated", "All DE genes"),
    pro_total = c(length(sets$pro_up), length(sets$pro_down),
                  length(pro_all)),
    ace_total = c(length(sets$ace_up), length(sets$ace_down),
                  length(ace_all)),
    overlap = c(length(intersect(sets$pro_up, sets$ace_up)),
                length(intersect(sets$pro_down, sets$ace_down)),
                length(intersect(pro_all, ace_all))),
    stringsAsFactors = FALSE)
  genes <- sort(union(pro_all, ace_all))
  pro_map <- stats::setNames(sets$pro$status, sets$pro$gene)
  ace_map <- stats::setNames(
    graph_joint_status(sets$ace$ace_fc, sets$ace$ace_p, settings),
    sets$ace$gene)
  data <- data.frame(
    gene = genes,
    protein_status = unname(pro_map[genes]),
    acetyl_status = unname(ace_map[genes]),
    stringsAsFactors = FALSE)
  data$protein_status[is.na(data$protein_status)] <- "Absent"
  data$acetyl_status[is.na(data$acetyl_status)] <- "Absent"
  data$shared_de <- data$protein_status %in% c("Up", "Down") &
    data$acetyl_status %in% c("Up", "Down")
  values <- c(
    protein_up = counts$pro_total[[1L]],
    acetyl_up = counts$ace_total[[1L]],
    shared_up = counts$overlap[[1L]],
    protein_down = counts$pro_total[[2L]],
    acetyl_down = counts$ace_total[[2L]],
    shared_down = counts$overlap[[2L]],
    protein_all_de = counts$pro_total[[3L]],
    acetyl_all_de = counts$ace_total[[3L]],
    shared_all_de = counts$overlap[[3L]],
    shared_discordant =
      counts$overlap[[3L]] -
      counts$overlap[[1L]] - counts$overlap[[2L]])
  list(data = data, summary = graph_joint_summary(values),
       plot = graph_joint_venn_plot(
         counts, "Proteomics vs Acetylomics: DE gene overlap",
         graph_joint_font_size(settings)),
       width = 15.0, height = 5.2)
}

graph_joint_build <- function(kind, protein_dir, acetyl_dir, settings) {
  inputs <- graph_joint_read(protein_dir, acetyl_dir)
  parsed <- graph_joint_settings(settings)
  if (identical(kind, "gene_venn")) {
    return(graph_joint_gene_venn(inputs, parsed))
  }
  if (identical(kind, "composition")) {
    return(graph_joint_composition(inputs, acetyl_dir, parsed))
  }
  shared <- graph_joint_shared(inputs, parsed)
  if (identical(kind, "nine_quadrant")) {
    return(graph_joint_nine_quadrant(shared, parsed))
  }
  if (identical(kind, "de_bar")) {
    return(graph_joint_de_bar(shared, parsed))
  }
  if (identical(kind, "de_venn")) {
    return(graph_joint_de_venn(shared, parsed))
  }
  stop("Unsupported joint graph kind: ", kind)
}
