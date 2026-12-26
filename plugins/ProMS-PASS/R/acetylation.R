# Acetylation gene-level processing. The calculation follows the corrected
# research script, while input validation and output types are explicit.

acetyl_samples <- c("SCRaV_1", "SCRaV_2", "SCRaV_3",
                    "Con_1", "Con_2", "Con_3")

acetyl_headers <- c("Protein accession", "Position", "Amino acid",
                    "Protein description", "Gene name", "Modified sequence",
                    paste("Intensity", acetyl_samples))
protein_headers <- c("Protein accession", "Protein description", "Gene name",
                     "Unique peptides", paste("LFQ intensity", acetyl_samples),
                     paste("Normalized", acetyl_samples),
                     "FC (SCRaV/Con)", "P-value")

acetyl_numeric_cell <- function(cell, column, row, allow_missing = FALSE) {
  if (length(cell) != 1L) stop("Invalid cell in ", column, " at Excel row ", row)
  if (is.na(cell)) {
    if (allow_missing) return(0)
    stop("Missing intensity in ", column, " at Excel row ", row)
  }
  if (is.numeric(cell) && !inherits(cell, c("Date", "POSIXt"))) {
    value <- as.numeric(cell)
  } else if (is.character(cell)) {
    text <- trimws(cell)
    if (allow_missing && (!nzchar(text) || toupper(text) %in% c("NA", "N/A"))) {
      return(0)
    }
    value <- suppressWarnings(as.numeric(text))
    if (is.na(value)) stop("Nonnumeric intensity in ", column,
                           " at Excel row ", row)
  } else {
    stop("Nonnumeric intensity in ", column, " at Excel row ", row)
  }
  if (!is.finite(value) || value < 0) {
    stop("Intensity must be finite and nonnegative in ", column,
         " at Excel row ", row)
  }
  value
}

acetyl_numeric_matrix <- function(df, columns, excel_first_row,
                                  allow_missing = FALSE) {
  out <- matrix(0, nrow(df), length(columns))
  colnames(out) <- columns
  for (j in seq_along(columns)) {
    cells <- df[[columns[[j]]]]
    out[, j] <- vapply(seq_along(cells), function(i) {
      acetyl_numeric_cell(cells[[i]], columns[[j]],
                          excel_first_row + i - 1L, allow_missing)
    }, numeric(1))
  }
  out
}

acetyl_is_total_row <- function(df) {
  n <- nrow(df)
  if (n < 2L) return(FALSE)
  last_meta <- unlist(df[n, 1:6, drop = FALSE], use.names = FALSE)
  if (!all(is.na(last_meta) | trimws(as.character(last_meta)) == "")) {
    return(FALSE)
  }
  cells <- lapply(df[n, 7:12, drop = FALSE], `[[`, 1L)
  formula <- vapply(seq_along(cells), function(j) {
    x <- cells[[j]]
    if (!is.character(x)) return(FALSE)
    letter <- LETTERS[[j + 6L]]
    expected <- sprintf("^=?SUM\\(\\$?%s\\$?3:\\$?%s\\$?%d\\)$",
                        letter, letter, n + 1L)
    grepl(expected, trimws(x), ignore.case = TRUE)
  }, logical(1))
  if (all(formula)) return(TRUE)
  totals <- vapply(cells, function(x) {
    if (is.numeric(x)) return(as.numeric(x))
    if (is.character(x)) return(suppressWarnings(as.numeric(trimws(x))))
    NA_real_
  }, numeric(1))
  if (any(!is.finite(totals))) return(FALSE)
  prior <- acetyl_numeric_matrix(df[-n, , drop = FALSE],
                                 acetyl_headers[7:12], 3L)
  isTRUE(all.equal(unname(totals), unname(colSums(prior)),
                   tolerance = 1e-8))
}

read_acetyl_input <- function(path) {
  if (!file.exists(path) || !grepl("\\.xlsx$", path, ignore.case = TRUE)) {
    stop("ACE input must be an existing .xlsx file: ", path)
  }
  header <- names(readxl::read_excel(path, sheet = 1, skip = 1,
                                     n_max = 0, .name_repair = "minimal"))
  has_geneid <- "NCBI GeneID" %in% header
  if (!identical(header, c(acetyl_headers, if (has_geneid) "NCBI GeneID"))) {
    stop("ACE headers/order differ from the expected 12-column SCRaV/Con layout")
  }
  df <- as.data.frame(readxl::read_excel(
    path, sheet = 1, skip = 1,
    col_types = c(rep("text", 6L), rep("list", 6L), if (has_geneid) "text"),
    .name_repair = "minimal"), check.names = FALSE)
  if (!nrow(df)) stop("ACE input has no site rows")
  if (acetyl_is_total_row(df)) df <- df[-nrow(df), , drop = FALSE]
  if (!nrow(df)) stop("ACE input has no site rows after removing total")
  gene <- trimws(df[["Gene name"]])
  bad_gene <- which(is.na(gene) | !nzchar(gene))
  if (length(bad_gene)) {
    stop("Missing ACE Gene name at Excel row ", bad_gene[[1L]] + 2L,
         "; rows cannot be merged under an Unknown label")
  }
  accession <- trimws(df[["Protein accession"]])
  bad_acc <- which(is.na(accession) | !nzchar(accession))
  if (length(bad_acc)) {
    stop("Missing ACE Protein accession at Excel row ", bad_acc[[1L]] + 2L)
  }
  df[["Gene name"]] <- gene
  df[["Protein accession"]] <- accession
  list(data = df,
       intensity = acetyl_numeric_matrix(df, acetyl_headers[7:12], 3L))
}

read_correction_protein <- function(path) {
  if (!file.exists(path) || !grepl("\\.xlsx$", path, ignore.case = TRUE)) {
    stop("Protein input must be an existing pro_centered.xlsx file: ", path)
  }
  sheets <- readxl::excel_sheets(path)
  if (!"Normalized_FC_Pval" %in% sheets) {
    stop("Protein workbook needs a Normalized_FC_Pval sheet")
  }
  header <- names(readxl::read_excel(path, sheet = "Normalized_FC_Pval",
                                     n_max = 0, .name_repair = "minimal"))
  if (!identical(header[header != "NCBI GeneID"], protein_headers) || anyDuplicated(header)) {
    stop("Protein headers/order differ from the expected pro_centered.xlsx SCRaV/Con layout")
  }
  df <- as.data.frame(readxl::read_excel(
    path, sheet = "Normalized_FC_Pval",
    col_types = vapply(header, function(x) {
      if (x %in% c(protein_headers[1:4], "NCBI GeneID")) "text"
      else if (x %in% protein_headers[5:16]) "list" else "skip"
    }, character(1)),
    .name_repair = "minimal"), check.names = FALSE)
  if (!nrow(df)) stop("Protein input has no rows")
  accession <- trimws(df[["Protein accession"]])
  bad_acc <- which(is.na(accession) | !nzchar(accession))
  if (length(bad_acc)) {
    stop("Missing protein accession at Excel row ", bad_acc[[1L]] + 1L)
  }
  df[["Protein accession"]] <- accession
  raw <- acetyl_numeric_matrix(df, protein_headers[5:10], 2L,
                               allow_missing = TRUE)
  normalized <- acetyl_numeric_matrix(df, protein_headers[11:16], 2L,
                                      allow_missing = TRUE)
  list(data = df, raw = raw, normalized = normalized)
}

acetyl_center_row <- function(values) {
  nonzero <- values[values != 0]
  if (!length(nonzero)) return(rep(0, length(values)))
  ifelse(values != 0, values / mean(nonzero), 0)
}

acetyl_fc <- function(values) {
  case <- values[1:3]
  control <- values[4:6]
  case <- case[!is.na(case) & case != 0]
  control <- control[!is.na(control) & control != 0]
  if (!length(control)) return(NA_real_)
  if (!length(case)) return(0)
  mean(case) / mean(control)
}

acetyl_pvalue <- function(values) {
  case <- values[1:3]
  control <- values[4:6]
  case <- case[!is.na(case) & case > 0]
  control <- control[!is.na(control) & control > 0]
  if (length(case) < 2L || length(control) < 2L) return(NA_real_)
  tryCatch(stats::t.test(log2(case), log2(control),
                         var.equal = TRUE)$p.value,
           error = function(e) NA_real_)
}

acetyl_data_frame <- function(ace, protein) {
  site <- ace$data
  genes <- site[["Gene name"]]
  unique_genes <- unique(genes)
  site_group <- match(genes, unique_genes)
  first_site <- match(unique_genes, genes)
  n <- length(unique_genes)
  sums <- matrix(0, n, 6L)
  counts <- tabulate(site_group, nbins = n)
  for (i in seq_along(site_group)) {
    j <- site_group[[i]]
    sums[j, ] <- sums[j, ] + ace$intensity[i, ]
  }
  ace_normalized <- matrix(0, n, 6L)
  for (i in seq_len(n)) {
    ace_normalized[i, ] <- round(acetyl_center_row(sums[i, ]), 6L)
  }

  pro_gene <- protein$data[["Gene name"]]
  pro_valid <- !is.na(pro_gene) & nzchar(trimws(pro_gene))
  pro_gene <- trimws(pro_gene)
  pro_unique <- unique(pro_gene[pro_valid])
  pro_group <- match(pro_gene, pro_unique)
  best_row <- rep(NA_integer_, length(pro_unique))
  best_total <- rep(-Inf, length(pro_unique))
  total <- rowSums(protein$raw)
  for (i in which(pro_valid)) {
    j <- pro_group[[i]]
    # Strict > keeps the first row in a tie, as in the corrected script.
    if (total[[i]] > best_total[[j]]) {
      best_row[[j]] <- i
      best_total[[j]] <- total[[i]]
    }
  }
  matched <- match(unique_genes, pro_unique)
  pro_normalized <- matrix(NA_real_, n, 6L)
  corrected <- matrix(NA_real_, n, 6L)
  correction_accession <- rep(NA_character_, n)
  for (i in seq_len(n)) {
    j <- matched[[i]]
    if (is.na(j)) next
    chosen <- best_row[[j]]
    pro_normalized[i, ] <- protein$normalized[chosen, ]
    correction_accession[[i]] <- protein$data[["Protein accession"]][[chosen]]
    valid <- ace_normalized[i, ] != 0 & pro_normalized[i, ] != 0
    corrected[i, valid] <- round(ace_normalized[i, valid] /
                                   pro_normalized[i, valid], 6L)
  }
  fc <- vapply(seq_len(n), function(i) acetyl_fc(corrected[i, ]), numeric(1))
  pvalue <- vapply(seq_len(n), function(i) acetyl_pvalue(corrected[i, ]),
                   numeric(1))
  fc <- round(fc, 6L)

  full <- data.frame(
    `ACE protein accession` = site[["Protein accession"]][first_site],
    `Gene name` = unique_genes,
    `Protein description` = site[["Protein description"]][first_site],
    `Peptide count` = counts,
    check.names = FALSE, stringsAsFactors = FALSE)
  for (j in seq_along(acetyl_samples)) {
    full[[paste0(acetyl_samples[[j]], "_sum")]] <- sums[, j]
  }
  for (j in seq_along(acetyl_samples)) {
    full[[paste0("Normalized_ACE_", acetyl_samples[[j]])]] <- ace_normalized[, j]
  }
  for (j in seq_along(acetyl_samples)) {
    full[[paste0("Normalized_PRO_", acetyl_samples[[j]])]] <- pro_normalized[, j]
  }
  for (j in seq_along(acetyl_samples)) {
    full[[paste0("Corrected_", acetyl_samples[[j]])]] <- corrected[, j]
  }
  full[["FC (Corrected)"]] <- fc
  full[["P-value (Corrected)"]] <- pvalue
  full[["Correction protein accession"]] <- correction_accession
  if ("NCBI GeneID" %in% names(site)) {
    # Only acetylation source rows participate; correction protein IDs never do.
    ids_by_group <- split(site[["NCBI GeneID"]], factor(site_group, levels = seq_len(n)))
    full[["NCBI GeneID"]] <- vapply(ids_by_group, function(values) {
      ids <- unique(trimws(values))
      if (length(ids) == 1L && !is.na(ids) && grepl("^[1-9][0-9]*$", ids)) ids
      else NA_character_
    }, character(1), USE.NAMES = FALSE)
  }

  case_n <- rowSums(!is.na(corrected[, 1:3, drop = FALSE]) &
                      corrected[, 1:3, drop = FALSE] != 0)
  control_n <- rowSums(!is.na(corrected[, 4:6, drop = FALSE]) &
                         corrected[, 4:6, drop = FALSE] != 0)
  keep <- case_n >= 2L & control_n >= 2L
  direction <- acetyl_directions(fc, pvalue)
  up <- keep & direction == "上调"
  down <- keep & direction == "下调"
  if (any(up & down)) stop("Invalid overlapping differential groups")
  list(full = full, filtered = full[keep, , drop = FALSE],
       up = full[up, , drop = FALSE], down = full[down, , drop = FALSE],
       n_sites = nrow(site), n_genes = n,
       matched = sum(!is.na(matched)), kept = sum(keep),
       up_count = sum(up), down_count = sum(down),
       case_n = case_n, control_n = control_n,
       fc = fc, pvalue = pvalue, keep = keep)
}

acetyl_positive_counts <- function(values) {
  positive <- !is.na(values) & values > 0
  cbind(rowSums(positive[, 1:3, drop = FALSE]),
        rowSums(positive[, 4:6, drop = FALSE]))
}

acetyl_directions <- function(fc, pvalue) {
  direction <- rep("未达阈值", length(fc))
  tested <- !is.na(fc) & !is.na(pvalue)
  direction[!tested] <- "FC 或 P 值不可计算"
  direction[tested & pvalue < 0.05 & fc >= 1.5] <- "上调"
  direction[tested & pvalue < 0.05 & fc > 0 & fc <= 0.667] <- "下调"
  direction
}

acetyl_supplement <- function(result, ace) {
  full <- result$full
  raw <- full[paste0(acetyl_samples, "_sum")]
  normalized_ace <- full[paste0("Normalized_ACE_", acetyl_samples)]
  normalized_pro <- full[paste0("Normalized_PRO_", acetyl_samples)]
  raw_n <- acetyl_positive_counts(raw)
  pro_n <- acetyl_positive_counts(normalized_pro)
  corrected_n <- cbind(result$case_n, result$control_n)
  specific <- raw_n >= 2L & raw_n[, 2:1, drop = FALSE] == 0L

  site <- ace$data
  lysine <- !is.na(site[["Amino acid"]]) & site[["Amino acid"]] == "K" &
    grepl("^[1-9][0-9]*$", site[["Position"]])
  site_n <- acetyl_positive_counts(ace$intensity)
  genes <- full[["Gene name"]]
  site_genes <- site[["Gene name"]]
  same_site <- cbind(
    genes %in% site_genes[lysine & site_n[, 1] >= 2L & site_n[, 2] == 0L],
    genes %in% site_genes[lysine & site_n[, 2] >= 2L & site_n[, 1] == 0L])
  supported <- corrected_n >= 2L & pro_n[, 2:1, drop = FALSE] >= 2L

  identity <- full[, 1:4]
  ids <- full[["NCBI GeneID"]]
  if (is.null(ids)) ids <- rep(NA_character_, nrow(full))
  identity[["NCBI GeneID"]] <- ids
  roles <- c("实验组", "对照组")
  samples <- paste(rep(roles, each = 3L), 1:3)
  names(raw) <- paste(samples, "原始乙酰化")
  names(normalized_ace) <- paste(samples, "乙酰化归一化值")
  names(normalized_pro) <- paste(samples, "蛋白归一化值")

  specific_tables <- lapply(1:2, function(side) {
    rows <- specific[, side]
    needs_pair <- corrected_n[rows, side] < 2L
    needs_pro <- pro_n[rows, 3L - side] < 2L
    evidence <- ifelse(same_site[rows, side], "同一位点重复检出", "同一位点重复不足")
    other_protein <- paste0(roles[[3L - side]], "蛋白定量")
    notes <- rep(paste0("本组有效配对和", other_protein, "达标"), sum(rows))
    notes[needs_pair] <- "本组有效样本配对不足"
    notes[needs_pro] <- paste0(other_protein, "不足")
    notes[needs_pair & needs_pro] <- paste0("本组有效样本配对不足、", other_protein, "不足")
    frame <- identity[rows, , drop = FALSE]
    frame[["同位点证据"]] <- as.character(evidence)
    frame <- cbind(frame, raw[rows, ], normalized_ace[rows, ], normalized_pro[rows, ])
    frame[["蛋白定量与配对说明"]] <- notes
    frame
  })

  raw_comparable <- raw_n[, 1] >= 2L & raw_n[, 2] >= 2L
  rows <- which(raw_comparable & !result$keep)
  raw_values <- as.matrix(raw)
  fc <- round(vapply(rows, function(i) acetyl_fc(raw_values[i, ]), numeric(1)), 6L)
  pvalue <- vapply(rows, function(i) acetyl_pvalue(raw_values[i, ]), numeric(1))
  direction <- acetyl_directions(fc, pvalue)
  uncorrected <- identity[rows, , drop = FALSE]
  uncorrected[["未校正 FC"]] <- fc
  uncorrected[["原始 P 值"]] <- pvalue
  uncorrected[["原阈值判定"]] <- direction
  uncorrected <- cbind(uncorrected, raw[rows, ], normalized_pro[rows, ])

  list(case = specific_tables[[1L]], control = specific_tables[[2L]],
       uncorrected = uncorrected, raw_comparable = sum(raw_comparable),
       remaining = sum(!raw_comparable & rowSums(specific) == 0L),
       repeats = rbind(colSums(specific), colSums(specific & raw_n == 2L),
                       colSums(specific & raw_n == 3L), colSums(specific & same_site),
                       colSums(specific & supported)),
       unique_ids = c(length(unique(ids[!is.na(ids) & specific[, 1L]])),
                      length(unique(ids[!is.na(ids) & specific[, 2L]])),
                      length(unique(ids[!is.na(ids) & rowSums(specific) > 0L]))))
}

acetyl_display_samples <- function(files = character()) {
  for (file in files) {
    mapping <- tryCatch(utils::read.csv(file, colClasses = "character",
                                        fileEncoding = "UTF-8-BOM"),
                        error = function(e) NULL)
    if (is.null(mapping) || nrow(mapping) != 6L ||
        !all(c("canonical", "group") %in% names(mapping))) next
    index <- match(acetyl_samples, mapping[["canonical"]])
    if (anyNA(index)) next
    sample <- if ("sample" %in% names(mapping)) mapping[["sample"]] else mapping[["experiment"]]
    group <- mapping[["group"]][index]
    groups <- unique(group)
    if (length(sample) == 6L && !anyNA(sample) && all(nzchar(sample)) &&
        !anyDuplicated(sample) && length(groups) == 2L && !anyNA(groups) &&
        all(nzchar(groups)) && identical(group, rep(groups, each = 3L))) {
      if (identical(groups, c("case", "control"))) groups <- c("实验组", "对照组")
      return(list(group = groups, sample = sample[index]))
    }
  }
  list(group = c("SCRaV", "Con"), sample = acetyl_samples)
}

acetyl_overview <- function(result, extra, display) {
  section <- function(category, item, total = NA_integer_, case = NA_integer_,
                      control = NA_integer_, note = "") {
    data.frame(`类别` = category, `统计项目` = item, `合计` = total,
               `实验组` = case, `对照组` = control, `说明` = note,
               check.names = FALSE)
  }
  fc <- result$fc[result$keep]
  pvalue <- result$pvalue[result$keep]
  corrected_n <- cbind(result$case_n, result$control_n)[result$keep, , drop = FALSE]
  corrected_direction <- acetyl_directions(fc, pvalue)
  raw_direction <- extra$uncorrected[["原阈值判定"]]
  direction_counts <- function(x) c(length(x), sum(x == "上调"), sum(x == "下调"),
                                    sum(x == "未达阈值"), sum(x == "FC 或 P 值不可计算"))
  up_fc <- result$up[["FC (Corrected)"]]
  down_fc <- result$down[["FC (Corrected)"]]
  roles <- c("实验组", "对照组")
  groups <- ifelse(display$group == roles, roles, paste(roles, display$group))
  rbind(
    section("样本对应", c("组别名称", paste("样本", 1:3)),
            note = c(paste(groups, collapse = "，"),
                     paste(display$sample[1:3], "/", display$sample[4:6]))),
    section("前处理", c("预处理总表", "可做蛋白校正后比较", "校正后未进入比较",
                        "可做原始强度比较", "未校正补充比较", "组特异检出", "其余重复不足"),
            c(result$n_genes, result$kept, result$n_genes - result$kept, extra$raw_comparable,
              nrow(extra$uncorrected), sum(extra$repeats[1L, ]), extra$remaining),
            note = c("Merged_Data 的全部基因", "两组各至少 2 个有效校正值",
                     "至少一组有效校正值少于 2 个", "两组各至少 2 次原始乙酰化检出",
                     "原始强度可比较，校正值不足", "本组至少 2 次原始乙酰化检出，另一组 0 次",
                     "保留在 Merged_Data 供复核")),
    section("校正后有效重复", c("2/3 有效", "3/3 有效"),
            case = c(sum(corrected_n[, 1L] == 2L), sum(corrected_n[, 1L] == 3L)),
            control = c(sum(corrected_n[, 2L] == 2L), sum(corrected_n[, 2L] == 3L)),
            note = "在 All_Filtered 中按组统计"),
    section("校正后统计", c("FC 可计算", "FC 不可计算", "P 值可计算", "P 值不可计算", "原始 P < 0.05"),
            c(sum(!is.na(fc)), sum(is.na(fc)), sum(!is.na(pvalue)), sum(is.na(pvalue)),
              sum(pvalue < 0.05, na.rm = TRUE))),
    section("组特异检出",
            c("组特异检出", "本组 2/3 检出", "本组 3/3 检出", "同一位点重复检出",
              "有蛋白校正支持", "有 NCBI GeneID"),
            c(rowSums(extra$repeats), extra$unique_ids[3L]),
            c(extra$repeats[, 1L], extra$unique_ids[1L]),
            c(extra$repeats[, 2L], extra$unique_ids[2L]),
            c("", "", "", "有同一赖氨酸位点达到本组至少 2 次、另一组 0 次",
              "本组至少 2 个有效校正值且另一组至少 2 个蛋白定量值，仅供复核",
              "不同有效 GeneID 的数量")),
    section("校正后比较", c("比较基因数", "上调", "下调", "未达阈值", "FC 或 P 值不可计算"),
            direction_counts(corrected_direction)),
    section("未校正补充比较", c("比较基因数", "上调", "下调", "未达阈值", "FC 或 P 值不可计算"),
            direction_counts(raw_direction),
            note = c("正值均值之比；原始正值 log2 双侧等方差 t 检验", "", "", "", "")),
    section("原始 P 值判定", c("上调", "下调"),
            note = c("FC ≥ 1.5 且 P < 0.05", "0 < FC ≤ 0.667 且 P < 0.05")),
    section("校正后上调 FC 区间", c("1.5 ≤ FC < 2", "2 ≤ FC < 3", "FC ≥ 3"),
            c(sum(up_fc < 2), sum(up_fc >= 2 & up_fc < 3), sum(up_fc >= 3))),
    section("校正后下调 FC 区间", c("0 < FC ≤ 0.2", "0.2 < FC ≤ 0.4", "0.4 < FC ≤ 0.667"),
            c(sum(down_fc <= 0.2), sum(down_fc > 0.2 & down_fc <= 0.4),
              sum(down_fc > 0.4))))
}

acetyl_workbook_sheets <- function(result, extra, display = acetyl_display_samples()) {
  list(
    `乙酰化统计总览` = acetyl_overview(result, extra, display),
    Merged_Data = result$full,
    All_Filtered = result$filtered,
    `Up (FC>=1.5 & P<0.05)` = result$up,
    `Down (FC<=0.667 & P<0.05)` = result$down,
    `实验组特异检出` = extra$case,
    `对照组特异检出` = extra$control,
    `未校正补充比较` = extra$uncorrected)
}
