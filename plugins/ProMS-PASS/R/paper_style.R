# Shared presentation-only style. Input tables, tests, selections stay untouched.
paper_active <- function() identical(Sys.getenv('PROMS_FIG_PAPER_STYLE'), '论文统一')
paper_number <- function(role, default) {
  value <- suppressWarnings(as.numeric(Sys.getenv(paste0('PROMS_FIG_',toupper(role)))))
  if (length(value)!=1L || !is.finite(value)) default else value
}
paper_family <- function() if (paper_active()) Sys.getenv('PROMS_FIG_PAPER_FONT','Arial') else 'sans'
prism_bar_theme <- function(font_size) {
  if (.Platform$OS.type == "windows") {
    grDevices::windowsFonts(Arial = grDevices::windowsFont("TT Arial"))
  }
  ggplot2::theme_classic(base_family = "Arial", base_size = font_size) +
    ggplot2::theme(
      axis.line = ggplot2::element_line(colour = "black", linewidth = 0.68),
      axis.ticks = ggplot2::element_line(colour = "black", linewidth = 0.68),
      axis.ticks.length = grid::unit(5, "pt"),
      axis.text = ggplot2::element_text(colour = "black", face = "bold"),
      axis.text.x = ggplot2::element_text(angle = 45, hjust = 1, vjust = 1),
      axis.title.y = ggplot2::element_text(face = "bold"),
      plot.title = ggplot2::element_text(hjust = 0.5, face = "bold"),
      legend.position = "right", legend.direction = "vertical"
    )
}

paper_plot <- function(plot) {
  if (!paper_active()) return(plot)
  family <- paper_family()
  bar <- any(vapply(plot$layers, function(layer) inherits(layer$geom, "GeomCol"), logical(1)))
  line_width <- paper_number('paper_line_width', .6)
  if (bar && line_width == .6) line_width <- 1.44
  plot <- plot + ggplot2::theme(
    text=ggplot2::element_text(family=family,colour='#222222'),
    plot.title=ggplot2::element_text(size=paper_number('title_size',10.8),face='bold',hjust=.5),
    axis.title=ggplot2::element_text(size=paper_number('axis_size',9)),
    axis.text=ggplot2::element_text(size=paper_number('tick_size',8.1),face=if (bar) 'bold' else 'plain'),
    legend.title=ggplot2::element_text(size=paper_number('legend_size',8.1)),
    legend.text=ggplot2::element_text(size=paper_number('legend_size',8.1)),
    strip.text=ggplot2::element_text(size=paper_number('label_size',8.1)),
    panel.background=ggplot2::element_rect(fill='white'),
    plot.background=ggplot2::element_rect(fill='white',colour=NA),
    panel.grid.minor=ggplot2::element_blank(),
    panel.grid.major=if (bar) ggplot2::element_blank() else ggplot2::element_line(colour='#ebebeb',linewidth=.2),
    axis.ticks=ggplot2::element_line(linewidth=line_width/2.845),
    axis.line=ggplot2::element_line(linewidth=line_width/2.845))
  for (i in seq_along(plot$layers)) {
    if (inherits(plot$layers[[i]]$geom,c('GeomText','GeomTextRepel','GeomLabel','GeomLabelRepel'))) {
      plot$layers[[i]]$aes_params$family <- family
      plot$layers[[i]]$aes_params$size <- paper_number('label_size',8.1)/2.845
    }
  }
  plot
}

prism_bar_grob <- function(plot, bar_layers, width, height) {
  # Use the export's physical dimensions, independent of DPI and canvas aspect ratio.
  probe <- tempfile(fileext = ".png")
  grDevices::png(probe, width = width, height = height, units = "in", res = 96)
  on.exit({
    grDevices::dev.off()
    unlink(probe)
  })
  built <- ggplot2::ggplot_build(plot)
  grob <- ggplot2::ggplot_gtable(built)
  panel_columns <- sort(unique(grob$layout$l[grepl("^panel($|-)", grob$layout$name)]))
  ranges <- vapply(built$layout$panel_params, function(panel) diff(panel$x.range), numeric(1))
  bar_data <- built$data[[bar_layers[[1L]]]]
  bar_fraction <- max(bar_data$xmax - bar_data$xmin)
  compact_stack <- bar_fraction < 0.60
  bar_mm <- if (compact_stack) 8.1 else 6.8
  step_mm <- if (compact_stack) 14.2 else 10.2
  fixed_mm <- grid::convertWidth(sum(grob$widths[-panel_columns]), "mm", valueOnly = TRUE)
  available_mm <- max(1, width * 25.4 - fixed_mm)
  step <- min(step_mm, bar_mm / bar_fraction, available_mm / sum(ranges))
  grob$widths[panel_columns] <- grid::unit(step * ranges, "mm")
  grob <- gtable::gtable_add_cols(grob, grid::unit(1, "null"), pos = 0)
  gtable::gtable_add_cols(grob, grid::unit(1, "null"))
}

paper_save <- function(filename, plot, ..., device=NULL) {
  plot <- paper_plot(plot)
  extension <- tolower(tools::file_ext(filename))
  bar_layers <- which(vapply(plot$layers, function(layer) inherits(layer$geom, "GeomCol"), logical(1)))
  if (length(bar_layers) && "width" %in% names(list(...))) {
    dimensions <- list(...)
    if (identical(dimensions$units, "in")) {
      plot <- prism_bar_grob(plot, bar_layers, dimensions$width, dimensions$height)
    }
  }
  if (extension=='pdf') device <- grDevices::cairo_pdf
  if (extension=='svg') device <- grDevices::svg
  if (is.null(device)) ggplot2::ggsave(filename=filename,plot=plot,...) else
    ggplot2::ggsave(filename=filename,plot=plot,device=device,...)
}

paper_grob <- function(grob, role="label") {
  if (!paper_active()) return(grob)
  if (inherits(grob,'text')) {
    grob$gp$fontfamily <- paper_family()
    grob$gp$fontsize <- paper_number(paste0(role,'_size'),8.1)
  }
  if (!is.null(grob$grobs)) {
    for (i in seq_along(grob$grobs)) {
      name <- if (!is.null(grob$layout)) grob$layout$name[[i]] else ''
      child_role <- if (name=='main') 'title' else if (name %in% c('row_names','col_names')) 'tick' else if (grepl('legend',name)) 'legend' else role
      grob$grobs[[i]] <- paper_grob(grob$grobs[[i]],child_role)
    }
  }
  if (!is.null(grob$children)) grob$children <- do.call(grid::gList,lapply(grob$children,paper_grob,role=role))
  grob
}
