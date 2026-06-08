import { Component, Input, Output, EventEmitter, signal, computed, ElementRef, HostListener } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MatChipsModule } from '@angular/material/chips';
import { MatIconModule } from '@angular/material/icon';

@Component({
  selector: 'app-multi-select-chip',
  standalone: true,
  imports: [CommonModule, FormsModule, MatChipsModule, MatIconModule],
  templateUrl: './multi-select-chip.component.html',
  styleUrls: ['./multi-select-chip.component.scss']
})
export class MultiSelectChipComponent {
  @Input() label = '';
  @Input() placeholder = 'Select...';
  @Input() set options(value: string[]) { this._options.set(value); }
  @Input() set selected(value: string[]) { this._selected.set([...value]); }
  @Output() selectedChange = new EventEmitter<string[]>();

  _options = signal<string[]>([]);
  _selected = signal<string[]>([]);
  searchText = signal('');
  isOpen = signal(false);

  filteredOptions = computed(() => {
    const q = this.searchText().toLowerCase();
    return this._options().filter(o => o.toLowerCase().includes(q));
  });

  constructor(private el: ElementRef) {}

  @HostListener('document:click', ['$event'])
  onDocClick(e: Event) {
    if (!this.el.nativeElement.contains(e.target)) this.isOpen.set(false);
  }

  toggleDropdown() {
    this.isOpen.update(v => !v);
    if (this.isOpen()) this.searchText.set('');
  }

  isChecked(opt: string): boolean { return this._selected().includes(opt); }

  toggleOption(opt: string) {
    const cur = [...this._selected()];
    const idx = cur.indexOf(opt);
    if (idx >= 0) cur.splice(idx, 1); else cur.push(opt);
    this._selected.set(cur);
    this.selectedChange.emit(cur);
  }

  removeChip(opt: string) {
    const cur = this._selected().filter(v => v !== opt);
    this._selected.set(cur);
    this.selectedChange.emit(cur);
  }
}
