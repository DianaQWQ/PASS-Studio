# Joint proteome/acetylome graph models and reusable figure styles.
# Inputs are selected Excel workbooks. No source file is modified.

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
  out$title <- if ("title" %in% names(settings) && !is.na(settings[["title"]])) settings[["title"]] else ""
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

graph_joint_read_table <- function(path, sheet, columns = character(), skip = 0L) {
  data <- tryCatch(readxl::read_excel(path, sheet = sheet, skip = skip,
                                     .name_repair = "minimal"),
                   error = function(e) stop("无法读取 Excel：", path, "；工作表：", sheet,
                                             "；", conditionMessage(e), call. = FALSE))
  graph_joint_require(data, columns, paste0(path, " / 工作表 ", sheet))
  data
}

graph_joint_read_optional_sheet <- function(path, sheet, columns = character(), sheets = NULL) {
  available <- if (is.null(sheets)) readxl::excel_sheets(path) else sheets
  if (!sheet %in% available) return(NULL)
  graph_joint_read_table(path, sheet, columns)
}

graph_joint_read <- function(protein_dir, acetyl_dir, kind = "nine_quadrant") {
  centered_path <- file.path(protein_dir, "pro_centered.xlsx")
  de_path <- file.path(protein_dir, "pro_DE.xlsx")
  ace_path <- file.path(acetyl_dir, "ace_pro_merged.xlsx")
  if (kind %in% c("gene_venn", "composition")) {
    columns <- if (kind == "composition") c("Protein accession", "Gene name") else "Gene name"
    pro_centered <- graph_joint_read_table(centered_path, "Normalized_FC_Pval", columns)
    ace_all <- graph_joint_read_table(ace_path, "Merged_Data", "Gene name")
    return(list(pro_centered = pro_centered, ace_all = ace_all))
  }
  pro_de <- graph_joint_read_table(de_path, "All", c("Protein accession", "Gene name", "P-value"))
  lfq <- grep("^LFQ intensity ", names(pro_de), value = TRUE)
  if (!length(lfq)) {
    stop(de_path, " / 工作表 All is missing columns: LFQ intensity 样本列")
  }
  fc <- "FC (SCRaV/Con)"
  if (!fc %in% names(pro_de)) {
    found <- grep("^FC [(].*[/].*[)]$", names(pro_de), value = TRUE)
    if (length(found) == 1L) names(pro_de)[names(pro_de) == found] <- fc
  }
  graph_joint_require(pro_de, fc, paste0(de_path, " / 工作表 All"))
  ace_all <- graph_joint_read_table(ace_path, "Merged_Data",
    c("ACE protein accession", "Gene name", "FC (Corrected)", "P-value (Corrected)"))
  out <- list(pro_de = pro_de, ace_all = ace_all, lfq = lfq)
  if (kind %in% c("de_bar", "de_venn")) {
    pro_sheets <- readxl::excel_sheets(de_path)
    ace_sheets <- readxl::excel_sheets(ace_path)
    out$pro_case_specific <- graph_joint_read_optional_sheet(
      de_path, "实验组特异检出", "Gene name", pro_sheets)
    out$pro_control_specific <- graph_joint_read_optional_sheet(
      de_path, "对照组特异检出", "Gene name", pro_sheets)
    out$ace_case_specific <- graph_joint_read_optional_sheet(
      ace_path, "实验组特异检出", "Gene name", ace_sheets)
    out$ace_control_specific <- graph_joint_read_optional_sheet(
      ace_path, "对照组特异检出", "Gene name", ace_sheets)
    out$ace_uncorrected <- graph_joint_read_optional_sheet(
      ace_path, "未校正补充比较", c("Gene name", "未校正 FC", "原始 P 值"), ace_sheets)
  }
  out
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
  list(
    pro = pro, pro_rows = inputs$pro_de, ace = ace, joint = joint,
    pro_case_specific = inputs$pro_case_specific,
    pro_control_specific = inputs$pro_control_specific,
    ace_case_specific = inputs$ace_case_specific,
    ace_control_specific = inputs$ace_control_specific,
    ace_uncorrected = inputs$ace_uncorrected)
}

graph_joint_summary <- function(values) {
  data.frame(metric = names(values), value = as.character(unname(values)),
             stringsAsFactors = FALSE)
}

graph_joint_venn_plot <- function(counts, title, font_size = 11, subtitle = NULL) {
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
      max(abs(ra - rb) + 0.20, min(0.58, ra + rb - 0.12))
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
    if (both == 0L) {
      num_x <- c(ca, (ca + cb) / 2, cb)
    } else {
      ov_left <- max(ca - ra, cb - rb)
      ov_right <- min(ca + ra, cb + rb)
      num_x <- c(((ca - ra) + ov_left) / 2, (ov_left + ov_right) / 2, (ov_right + (cb + rb)) / 2)
    }
    numbers[[i]] <- data.frame(
      panel = panel,
      x = num_x,
      y = c(0, 0.02, 0),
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
    ggplot2::labs(title = title, subtitle = subtitle) +
    ggplot2::theme_void(base_family = "Arial", base_size = font_size) +
    ggplot2::theme(
      plot.title = ggplot2::element_text(hjust = 0.5, face = "bold",
                                         size = 16 * font_size / 11),
      plot.subtitle = ggplot2::element_text(hjust = 0.5, colour = "#555555",
                                            size = 10.5 * font_size / 11,
                                            margin = ggplot2::margin(t = 2, b = 6)),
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

graph_joint_ace_raw <- function(acetyl_dir) {
  graph_joint_read_table(file.path(acetyl_dir, "ace.xlsx"), 1L,
                         "Protein accession", skip = 1L)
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
  plot_data <- data
  plot_data$omics <- factor(plot_data$omics, levels = c("Proteomics", "Acetylomics"))
  plot_data$fill <- ifelse(plot_data$omics == "Proteomics", "#90BFF9",
                          ifelse(plot_data$category == "Total entries", "#F94040", "#FFE0E0"))
  plot <- ggplot2::ggplot(plot_data, ggplot2::aes(x = category, y = count)) +
    ggplot2::geom_col(ggplot2::aes(fill = fill), width = 0.66) +
    ggplot2::geom_text(ggplot2::aes(label = count), vjust = -0.35,
                       family = "Arial", size = font_size / ggplot2::.pt) +
    ggplot2::scale_fill_identity() +
    ggplot2::scale_y_continuous(expand = ggplot2::expansion(mult = c(0, 0.12))) +
    ggplot2::facet_grid(~omics, switch = "x") +
    ggplot2::labs(x = NULL, y = "Count") +
    prism_bar_theme(font_size) +
    ggplot2::theme(strip.background = ggplot2::element_blank(),
                   strip.placement = "outside",
                   strip.text = ggplot2::element_text(face = "bold"),
                   panel.spacing = grid::unit(0, "pt"))
  values <- stats::setNames(data$count,
                             paste(tolower(data$omics),
                                   gsub(" ", "_", tolower(as.character(data$category))),
                                   sep = "_"))
  list(data = data, summary = graph_joint_summary(values),
       plot = plot, width = 5.2, height = 4.35)
}

graph_joint_specific_totals <- function(df) {
  if (is.null(df) || !nrow(df)) {
    return(stats::setNames(numeric(0), character(0)))
  }
  genes <- graph_joint_keys(df[["Gene name"]])
  valid <- which(!is.na(genes))
  if (!length(valid)) {
    return(stats::setNames(numeric(0), character(0)))
  }
  lfq <- grep("^LFQ intensity ", names(df), value = TRUE)
  if (length(lfq)) {
    signal <- vapply(lfq, function(column) {
      values <- suppressWarnings(as.numeric(df[[column]]))
      values[!is.finite(values) | values < 0] <- 0
      values
    }, numeric(nrow(df)))
    if (is.null(dim(signal))) {
      totals <- as.numeric(signal)
    } else {
      totals <- rowSums(signal)
    }
  } else {
    totals <- rep(0, nrow(df))
  }
  groups <- split(valid, genes[valid])
  vapply(groups, function(indices) max(totals[indices]), numeric(1))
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
  pro <- data.frame(
    gene = names(pro_status),
    status = unname(pro_status),
    source = ifelse(unname(pro_status) %in% c("Up", "Down"), "Conventional", "Not DE"),
    stringsAsFactors = FALSE)

  pro_has_specific <- !is.null(shared$pro_case_specific) || !is.null(shared$pro_control_specific)
  if (pro_has_specific) {
    case_totals <- graph_joint_specific_totals(shared$pro_case_specific)
    ctrl_totals <- graph_joint_specific_totals(shared$pro_control_specific)
    spec_genes <- sort(union(names(case_totals), names(ctrl_totals)))
    pro_index <- stats::setNames(seq_len(nrow(pro)), pro$gene)
    extra_genes <- character(0)
    extra_status <- character(0)
    for (g in spec_genes) {
      idx <- unname(pro_index[g])
      if (!is.na(idx) && pro$status[[idx]] %in% c("Up", "Down")) {
        next
      }
      in_case <- g %in% names(case_totals)
      in_ctrl <- g %in% names(ctrl_totals)
      direction <- if (in_case && in_ctrl) {
        if (case_totals[[g]] >= ctrl_totals[[g]]) "Up" else "Down"
      } else if (in_case) {
        "Up"
      } else {
        "Down"
      }
      if (!is.na(idx)) {
        pro$status[[idx]] <- direction
        pro$source[[idx]] <- "Group-specific"
      } else {
        extra_genes <- c(extra_genes, g)
        extra_status <- c(extra_status, direction)
      }
    }
    if (length(extra_genes)) {
      pro <- rbind(pro, data.frame(
        gene = extra_genes,
        status = extra_status,
        source = rep("Group-specific", length(extra_genes)),
        stringsAsFactors = FALSE))
    }
    pro <- pro[order(pro$gene), , drop = FALSE]
    rownames(pro) <- NULL
  }

  ace <- shared$ace
  ace$status <- graph_joint_status(ace$ace_fc, ace$ace_p, settings)
  ace$source <- ifelse(ace$status %in% c("Up", "Down"), "Corrected", "Not DE")

  ace_has_specific <- !is.null(shared$ace_case_specific) || !is.null(shared$ace_control_specific)
  if (ace_has_specific) {
    ace_case <- if (!is.null(shared$ace_case_specific)) {
      graph_joint_unique(shared$ace_case_specific[["Gene name"]])
    } else character(0)
    ace_ctrl <- if (!is.null(shared$ace_control_specific)) {
      graph_joint_unique(shared$ace_control_specific[["Gene name"]])
    } else character(0)
    spec_genes <- sort(union(ace_case, ace_ctrl))
    ace_index <- stats::setNames(seq_len(nrow(ace)), ace$gene)
    extra_rows <- list()
    for (g in spec_genes) {
      idx <- unname(ace_index[g])
      if (!is.na(idx) && ace$status[[idx]] %in% c("Up", "Down")) {
        next
      }
      direction <- if (g %in% ace_case) "Up" else "Down"
      if (!is.na(idx)) {
        ace$status[[idx]] <- direction
        ace$source[[idx]] <- "Group-specific"
      } else {
        extra_rows[[length(extra_rows) + 1L]] <- data.frame(
          gene = g, ace_accession = NA_character_, ace_fc = NA_real_,
          ace_p = NA_real_, status = direction, source = "Group-specific",
          stringsAsFactors = FALSE)
      }
    }
    if (length(extra_rows)) {
      ace <- rbind(ace, do.call(rbind, extra_rows))
      rownames(ace) <- NULL
    }
  }

  ace_has_uncorrected <- !is.null(shared$ace_uncorrected)
  if (ace_has_uncorrected && nrow(shared$ace_uncorrected)) {
    udf <- shared$ace_uncorrected
    ugenes <- graph_joint_keys(udf[["Gene name"]])
    ufc <- suppressWarnings(as.numeric(udf[["未校正 FC"]]))
    up <- suppressWarnings(as.numeric(udf[["原始 P 值"]]))
    ustatus <- graph_joint_status(ufc, up, settings)
    valid_u <- which(!is.na(ugenes) & ustatus %in% c("Up", "Down"))
    if (length(valid_u)) {
      ubygene <- split(valid_u, ugenes[valid_u])
      ace_index <- stats::setNames(seq_len(nrow(ace)), ace$gene)
      extra_rows <- list()
      for (g in sort(names(ubygene))) {
        idx <- unname(ace_index[g])
        if (!is.na(idx) && ace$status[[idx]] %in% c("Up", "Down")) {
          next
        }
        cand <- ubygene[[g]]
        chosen <- cand[order(up[cand], -abs(log2(ufc[cand])), cand)[[1L]]]
        direction <- ustatus[[chosen]]
        if (!is.na(idx)) {
          ace$status[[idx]] <- direction
          ace$source[[idx]] <- "Uncorrected"
        } else {
          extra_rows[[length(extra_rows) + 1L]] <- data.frame(
            gene = g, ace_accession = NA_character_, ace_fc = NA_real_,
            ace_p = NA_real_, status = direction, source = "Uncorrected",
            stringsAsFactors = FALSE)
        }
      }
      if (length(extra_rows)) {
        ace <- rbind(ace, do.call(rbind, extra_rows))
        rownames(ace) <- NULL
      }
    }
  }

  counts <- list(
    pro_up_conv = sum(pro$status == "Up" & pro$source == "Conventional"),
    pro_up_spec = sum(pro$status == "Up" & pro$source == "Group-specific"),
    pro_down_conv = sum(pro$status == "Down" & pro$source == "Conventional"),
    pro_down_spec = sum(pro$status == "Down" & pro$source == "Group-specific"),
    ace_up_corr = sum(ace$status == "Up" & ace$source == "Corrected"),
    ace_up_spec = sum(ace$status == "Up" & ace$source == "Group-specific"),
    ace_up_unc = sum(ace$status == "Up" & ace$source == "Uncorrected"),
    ace_down_corr = sum(ace$status == "Down" & ace$source == "Corrected"),
    ace_down_spec = sum(ace$status == "Down" & ace$source == "Group-specific"),
    ace_down_unc = sum(ace$status == "Down" & ace$source == "Uncorrected")
  )
  list(
    pro_up = pro$gene[pro$status == "Up"],
    pro_down = pro$gene[pro$status == "Down"],
    ace_up = ace$gene[ace$status == "Up"],
    ace_down = ace$gene[ace$status == "Down"],
    pro = pro, ace = ace,
    counts = counts,
    pro_has_specific = pro_has_specific,
    ace_has_specific = ace_has_specific,
    ace_has_uncorrected = ace_has_uncorrected,
    has_supplemental = pro_has_specific || ace_has_specific || ace_has_uncorrected)
}

graph_joint_de_bar <- function(shared, settings) {
  font_size <- graph_joint_font_size(settings)
  sets <- graph_joint_de_sets(shared, settings)
  cnt <- sets$counts
  pro_up_total <- length(sets$pro_up)
  pro_down_total <- length(sets$pro_down)
  ace_up_total <- length(sets$ace_up)
  ace_down_total <- length(sets$ace_down)
  fmt <- function(x) as.character(as.integer(x))

  up_color <- "#F94040"
  down_color <- "#90BFF9"
  up_spec_color <- "#FF9393"
  down_spec_color <- "#BDDAFC"
  up_unc_color <- "#FFE0E0"
  down_unc_color <- "#E4EFFF"

  if (!sets$has_supplemental) {
    data <- data.frame(
      omics = rep(c("Proteomics", "Acetylomics (corrected)"), each = 2L),
      regulation = rep(c("Up-regulated", "Down-regulated"), 2L),
      source = rep(c("conventional", "corrected"), each = 2L),
      source_label = rep(c("Conventional DE", "Corrected DE"), each = 2L),
      count = c(pro_up_total, pro_down_total, ace_up_total, ace_down_total),
      total = c(pro_up_total, pro_down_total, ace_up_total, ace_down_total),
      color = rep(c(up_color, down_color), 2L),
      stringsAsFactors = FALSE)
    plot_df <- data
    plot_df$omics <- factor(plot_df$omics,
                            levels = c("Proteomics", "Acetylomics (corrected)"))
    plot_df$regulation <- factor(plot_df$regulation,
                                 levels = c("Up-regulated", "Down-regulated"))
    plot_df$direction <- factor(ifelse(plot_df$regulation == "Up-regulated", "Up", "Down"),
                                levels = c("Up", "Down"))
    plot <- ggplot2::ggplot(plot_df, ggplot2::aes(x = direction, y = count, fill = regulation)) +
      ggplot2::geom_col(width = 0.52) +
      ggplot2::geom_text(ggplot2::aes(label = count), vjust = -0.35,
                         family = "Arial", size = font_size / ggplot2::.pt) +
      ggplot2::scale_y_continuous(expand = ggplot2::expansion(mult = c(0, 0.14))) +
      ggplot2::scale_fill_manual(values = c(
        "Up-regulated" = up_color, "Down-regulated" = down_color), guide = "none") +
      ggplot2::facet_grid(~omics, switch = "x") +
      ggplot2::labs(x = NULL, y = "Count") +
      prism_bar_theme(font_size) +
      ggplot2::theme(strip.placement = "outside", strip.background = ggplot2::element_blank(),
                     strip.text = ggplot2::element_text(face = "bold"),
                     panel.spacing = grid::unit(0, "pt"))
    values <- c(protein_up = pro_up_total,
                protein_down = pro_down_total,
                acetyl_up = ace_up_total,
                acetyl_down = ace_down_total)
    return(list(data = data, summary = graph_joint_summary(values),
                plot = plot, width = 5.7, height = 4.35))
  }

  ace_omics <- if (sets$ace_has_uncorrected) "Acetylomics" else "Acetylomics (corrected)"
  rows <- list(
    data.frame(omics = "Proteomics", regulation = "Up-regulated",
               source = "conventional", source_label = "Conventional DE",
               legend_key = "Up: Conventional / Corrected",
               count = cnt$pro_up_conv, total = pro_up_total,
               color = up_color, dark = TRUE, stringsAsFactors = FALSE),
    data.frame(omics = "Proteomics", regulation = "Down-regulated",
               source = "conventional", source_label = "Conventional DE",
               legend_key = "Down: Conventional / Corrected",
               count = cnt$pro_down_conv, total = pro_down_total,
               color = down_color, dark = TRUE, stringsAsFactors = FALSE)
  )
  if (sets$pro_has_specific) {
    rows[[length(rows) + 1L]] <- data.frame(
      omics = "Proteomics", regulation = "Up-regulated",
      source = "group_specific", source_label = "Group-specific",
      legend_key = "Up: Group-specific",
      count = cnt$pro_up_spec, total = pro_up_total,
      color = up_spec_color, dark = FALSE, stringsAsFactors = FALSE)
    rows[[length(rows) + 1L]] <- data.frame(
      omics = "Proteomics", regulation = "Down-regulated",
      source = "group_specific", source_label = "Group-specific",
      legend_key = "Down: Group-specific",
      count = cnt$pro_down_spec, total = pro_down_total,
      color = down_spec_color, dark = FALSE, stringsAsFactors = FALSE)
  }
  rows[[length(rows) + 1L]] <- data.frame(
    omics = ace_omics, regulation = "Up-regulated",
    source = "corrected", source_label = "Corrected DE",
    legend_key = "Up: Conventional / Corrected",
    count = cnt$ace_up_corr, total = ace_up_total,
    color = up_color, dark = TRUE, stringsAsFactors = FALSE)
  rows[[length(rows) + 1L]] <- data.frame(
    omics = ace_omics, regulation = "Down-regulated",
    source = "corrected", source_label = "Corrected DE",
    legend_key = "Down: Conventional / Corrected",
    count = cnt$ace_down_corr, total = ace_down_total,
    color = down_color, dark = TRUE, stringsAsFactors = FALSE)
  if (sets$ace_has_specific) {
    rows[[length(rows) + 1L]] <- data.frame(
      omics = ace_omics, regulation = "Up-regulated",
      source = "group_specific", source_label = "Group-specific",
      legend_key = "Up: Group-specific",
      count = cnt$ace_up_spec, total = ace_up_total,
      color = up_spec_color, dark = FALSE, stringsAsFactors = FALSE)
    rows[[length(rows) + 1L]] <- data.frame(
      omics = ace_omics, regulation = "Down-regulated",
      source = "group_specific", source_label = "Group-specific",
      legend_key = "Down: Group-specific",
      count = cnt$ace_down_spec, total = ace_down_total,
      color = down_spec_color, dark = FALSE, stringsAsFactors = FALSE)
  }
  if (sets$ace_has_uncorrected) {
    rows[[length(rows) + 1L]] <- data.frame(
      omics = ace_omics, regulation = "Up-regulated",
      source = "uncorrected", source_label = "Uncorrected DE",
      legend_key = "Up: Uncorrected",
      count = cnt$ace_up_unc, total = ace_up_total,
      color = up_unc_color, dark = FALSE, stringsAsFactors = FALSE)
    rows[[length(rows) + 1L]] <- data.frame(
      omics = ace_omics, regulation = "Down-regulated",
      source = "uncorrected", source_label = "Uncorrected DE",
      legend_key = "Down: Uncorrected",
      count = cnt$ace_down_unc, total = ace_down_total,
      color = down_unc_color, dark = FALSE, stringsAsFactors = FALSE)
  }

  plot_df <- do.call(rbind, rows)
  source_rank <- c(conventional = 1L, corrected = 1L, group_specific = 2L, uncorrected = 3L)
  plot_df$omics <- factor(plot_df$omics, levels = c("Proteomics", ace_omics))
  plot_df$regulation <- factor(plot_df$regulation, levels = c("Up-regulated", "Down-regulated"))
  plot_df <- plot_df[order(plot_df$omics, plot_df$regulation, source_rank[plot_df$source]), , drop = FALSE]
  rownames(plot_df) <- NULL

  plot_df$bar_id <- paste0(as.character(plot_df$omics), "|", as.character(plot_df$regulation))
  plot_df$bar_label <- factor(ifelse(plot_df$regulation == "Up-regulated", "Up", "Down"),
                             levels = c("Up", "Down"))

  # Compute cumulative midpoints for tall-segment inside labels.
  plot_df$y_mid <- 0
  for (bid in unique(plot_df$bar_id)) {
    idx <- which(plot_df$bar_id == bid)
    tops <- cumsum(plot_df$count[idx])
    bottoms <- c(0, head(tops, -1L))
    plot_df$y_mid[idx] <- bottoms + plot_df$count[idx] / 2
  }
  max_total <- max(c(pro_up_total, pro_down_total, ace_up_total, ace_down_total, 0L))
  ylim_top <- if (max_total > 0) max_total * 1.16 else 1
  plot_df$seg_label <- ifelse(
    plot_df$count > 0 & plot_df$count >= 0.062 * ylim_top,
    vapply(plot_df$count, fmt, character(1)), "")

  totals_df <- unique(plot_df[, c("omics", "regulation", "bar_label", "total")])
  totals_df$total_label <- vapply(totals_df$total, fmt, character(1))

  legend_levels <- c("Up: Conventional / Corrected")
  if (sets$pro_has_specific || sets$ace_has_specific) {
    legend_levels <- c(legend_levels, "Up: Group-specific")
  }
  if (sets$ace_has_uncorrected) {
    legend_levels <- c(legend_levels, "Up: Uncorrected")
  }
  legend_levels <- c(legend_levels, "Down: Conventional / Corrected")
  if (sets$pro_has_specific || sets$ace_has_specific) {
    legend_levels <- c(legend_levels, "Down: Group-specific")
  }
  if (sets$ace_has_uncorrected) {
    legend_levels <- c(legend_levels, "Down: Uncorrected")
  }
  palette <- c(
    "Up: Conventional / Corrected" = up_color,
    "Up: Group-specific" = up_spec_color,
    "Up: Uncorrected" = up_unc_color,
    "Down: Conventional / Corrected" = down_color,
    "Down: Group-specific" = down_spec_color,
    "Down: Uncorrected" = down_unc_color)
  plot_df$legend_key <- factor(plot_df$legend_key, levels = legend_levels)

  up_keys <- legend_levels[startsWith(legend_levels, "Up: ")]
  paired_fill <- function(data, params, size) {
    up_fill <- data$fill
    down_fill <- unname(palette[sub("^Up:", "Down:",
                                    up_keys[match(up_fill, palette[up_keys])])])
    grid::grobTree(
      grid::rectGrob(x = 0.25, width = 0.5, height = 0.65,
                     gp = grid::gpar(fill = up_fill, col = NA)),
      grid::rectGrob(x = 0.75, width = 0.5, height = 0.65,
                     gp = grid::gpar(fill = down_fill, col = NA))
    )
  }
  plot <- ggplot2::ggplot(
    plot_df, ggplot2::aes(x = bar_label, y = count, fill = legend_key)) +
    ggplot2::geom_col(
      width = 0.52, colour = "white", linewidth = 0.23,
      key_glyph = paired_fill, position = ggplot2::position_stack(reverse = TRUE)) +
    ggplot2::geom_text(
      data = plot_df[nzchar(plot_df$seg_label), , drop = FALSE],
      ggplot2::aes(x = bar_label, y = y_mid, label = seg_label),
      inherit.aes = FALSE, colour = "black", family = "Arial",
      size = 0.8 * font_size / ggplot2::.pt, fontface = "bold") +
    ggplot2::geom_text(
      data = totals_df,
      ggplot2::aes(x = bar_label, y = total, label = total_label),
      inherit.aes = FALSE,
      vjust = -0.35, size = font_size / ggplot2::.pt,
      family = "Arial", colour = "black") +
    ggplot2::scale_fill_manual(
      values = palette[legend_levels], breaks = up_keys,
      labels = sub("^Up: ", "", up_keys), drop = FALSE) +
    ggplot2::scale_y_continuous(
      limits = c(0, ylim_top), expand = ggplot2::expansion(mult = c(0, 0))) +
    ggplot2::facet_grid(~omics, switch = "x") +
    ggplot2::guides(fill = ggplot2::guide_legend(ncol = 1L)) +
    ggplot2::labs(x = NULL, y = "Count", fill = NULL) +
    prism_bar_theme(font_size) +
    ggplot2::theme(
      strip.placement = "outside", strip.background = ggplot2::element_blank(),
      strip.text = ggplot2::element_text(face = "bold"),
      panel.spacing = grid::unit(0, "pt"))

  data <- data.frame(
    omics = as.character(plot_df$omics),
    regulation = as.character(plot_df$regulation),
    source = plot_df$source,
    source_label = plot_df$source_label,
    count = as.integer(plot_df$count),
    total = as.integer(plot_df$total),
    color = plot_df$color,
    stringsAsFactors = FALSE)
  values <- c(
    protein_up = pro_up_total,
    protein_down = pro_down_total,
    acetyl_up = ace_up_total,
    acetyl_down = ace_down_total,
    protein_up_conventional = cnt$pro_up_conv,
    protein_up_group_specific = cnt$pro_up_spec,
    protein_down_conventional = cnt$pro_down_conv,
    protein_down_group_specific = cnt$pro_down_spec,
    acetyl_up_corrected = cnt$ace_up_corr,
    acetyl_up_group_specific = cnt$ace_up_spec,
    acetyl_up_uncorrected = cnt$ace_up_unc,
    acetyl_down_corrected = cnt$ace_down_corr,
    acetyl_down_group_specific = cnt$ace_down_spec,
    acetyl_down_uncorrected = cnt$ace_down_unc)
  list(data = data, summary = graph_joint_summary(values),
       plot = plot, width = 5.7, height = 4.35)
}

graph_joint_de_venn <- function(shared, settings) {
  sets <- graph_joint_de_sets(shared, settings)
  cnt <- sets$counts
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
  pro_src <- stats::setNames(sets$pro$source, sets$pro$gene)
  ace_map <- stats::setNames(sets$ace$status, sets$ace$gene)
  ace_src <- stats::setNames(sets$ace$source, sets$ace$gene)
  data <- data.frame(
    gene = genes,
    protein_status = unname(pro_map[genes]),
    protein_source = unname(pro_src[genes]),
    acetyl_status = unname(ace_map[genes]),
    acetyl_source = unname(ace_src[genes]),
    stringsAsFactors = FALSE)
  data$protein_status[is.na(data$protein_status)] <- "Absent"
  data$protein_source[is.na(data$protein_source)] <- "Absent"
  data$acetyl_status[is.na(data$acetyl_status)] <- "Absent"
  data$acetyl_source[is.na(data$acetyl_source)] <- "Absent"
  data$shared_de <- data$protein_status %in% c("Up", "Down") &
    data$acetyl_status %in% c("Up", "Down")

  pro_up_conv <- sets$pro$gene[sets$pro$status == "Up" & sets$pro$source == "Conventional"]
  pro_down_conv <- sets$pro$gene[sets$pro$status == "Down" & sets$pro$source == "Conventional"]
  ace_up_corr <- sets$ace$gene[sets$ace$status == "Up" & sets$ace$source == "Corrected"]
  ace_down_corr <- sets$ace$gene[sets$ace$status == "Down" & sets$ace$source == "Corrected"]
  pro_all_conv <- union(pro_up_conv, pro_down_conv)
  ace_all_corr <- union(ace_up_corr, ace_down_corr)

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
  if (sets$has_supplemental) {
    values <- c(
      values,
      protein_up_conventional = cnt$pro_up_conv,
      protein_up_group_specific = cnt$pro_up_spec,
      protein_down_conventional = cnt$pro_down_conv,
      protein_down_group_specific = cnt$pro_down_spec,
      acetyl_up_corrected = cnt$ace_up_corr,
      acetyl_up_group_specific = cnt$ace_up_spec,
      acetyl_up_uncorrected = cnt$ace_up_unc,
      acetyl_down_corrected = cnt$ace_down_corr,
      acetyl_down_group_specific = cnt$ace_down_spec,
      acetyl_down_uncorrected = cnt$ace_down_unc,
      shared_up_conventional_only = length(intersect(pro_up_conv, ace_up_corr)),
      shared_down_conventional_only = length(intersect(pro_down_conv, ace_down_corr)),
      shared_all_de_conventional_only = length(intersect(pro_all_conv, ace_all_corr)))
  }
  subtitle <- if (sets$has_supplemental) {
    if (sets$ace_has_uncorrected) {
      "Includes group-specific detections and acetyl uncorrected supplemental DE"
    } else {
      "Includes group-specific detections"
    }
  } else NULL
  list(data = data, summary = graph_joint_summary(values),
       plot = graph_joint_venn_plot(
         counts, "Proteomics vs Acetylomics: DE gene overlap",
         graph_joint_font_size(settings), subtitle = subtitle),
       width = 15.0, height = 5.2)
}

graph_joint_build <- function(kind, protein_dir, acetyl_dir, settings) {
  inputs <- graph_joint_read(protein_dir, acetyl_dir, kind)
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
