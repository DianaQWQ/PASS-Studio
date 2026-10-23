# The split pipeline reuses the existing volcano renderer without changing
# the combined pipeline or adding plot settings to preprocessing.
prepare_volcano_input <- function(result) {
  data <- result$all
  gene <- as.character(data[["Gene name"]])
  absent <- is.na(gene) | !nzchar(trimws(gene))
  gene[absent] <- as.character(data[["Protein accession"]][absent])
  data.frame(
    input_excel_row = which(result$keep) + 1L,
    protein_accession = as.character(data[["Protein accession"]]),
    gene = gene,
    fc = as.numeric(data[[result$fc_column]]),
    p_value = as.numeric(data[["P-value"]]),
    stringsAsFactors = FALSE
  )
}

make_split_volcano <- function(input, analysis, preset) {
  rows <- input$input_excel_row - 1L
  if (!length(rows) || is.unsorted(rows, strictly = TRUE)) {
    stop("Volcano input rows must be strictly increasing")
  }
  all <- data.frame(
    "Protein accession" = input$protein_accession,
    "Gene name" = input$gene,
    "FC" = input$fc,
    "P-value" = input$p_value,
    check.names = FALSE, stringsAsFactors = FALSE
  )
  keep <- rep(FALSE, max(rows))
  keep[rows] <- TRUE
  make_protein_volcano(
    list(all = all, keep = keep, fc_column = "FC"),
    analysis, preset
  )
}

# Prepare plot-only data from the verified analysis tables at drawing time.
# Match the centered table to preserve original Excel row numbers for old/new runs.
prepare_volcano_from_tables <- function(differential_path, centered_path, analysis) {
  data <- as.data.frame(readxl::read_excel(differential_path, sheet = "All",
                        na = c("N/A", "NA", "")), check.names = FALSE)
  centered <- readxl::read_excel(centered_path, sheet = "Normalized_FC_Pval",
                                na = c("N/A", "NA", ""))
  fc_column <- sprintf("FC (%s/%s)", analysis$case_group, analysis$control_group)
  required <- c("Protein accession", "Gene name", fc_column, "P-value")
  if (length(setdiff(required, names(data))) || !nrow(data) ||
      !"Protein accession" %in% names(centered)) stop("Invalid differential analysis table")
  ids <- as.character(data[["Protein accession"]])
  rows <- match(ids, as.character(centered[["Protein accession"]]))
  if (anyNA(rows) || anyDuplicated(ids) || is.unsorted(rows, strictly = TRUE)) {
    stop("Differential rows do not match the centered result in source order")
  }
  gene <- as.character(data[["Gene name"]])
  absent <- is.na(gene) | !nzchar(trimws(gene))
  gene[absent] <- ids[absent]
  data.frame(input_excel_row = rows + 1L, protein_accession = ids,
             gene = gene, fc = as.numeric(data[[fc_column]]),
             p_value = as.numeric(data[["P-value"]]), stringsAsFactors = FALSE)
}
