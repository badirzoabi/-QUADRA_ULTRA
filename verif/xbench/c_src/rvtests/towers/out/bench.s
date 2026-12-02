	.file	"bench.c"
	.option nopic
	.attribute arch, "rv32i2p1_m2p0"
	.attribute unaligned_access, 0
	.attribute stack_align, 16
	.text
	.align	2
	.globl	list_getSize
	.type	list_getSize, @function
list_getSize:
	lw	a0,0(a0)
	ret
	.size	list_getSize, .-list_getSize
	.align	2
	.globl	list_init
	.type	list_init, @function
list_init:
	sw	zero,0(a0)
	sw	zero,4(a0)
	ret
	.size	list_init, .-list_init
	.align	2
	.globl	list_push
	.type	list_push, @function
list_push:
	lui	a4,%hi(.LANCHOR0)
	addi	a4,a4,%lo(.LANCHOR0)
	lw	a5,4(a4)
	lw	a3,4(a5)
	sw	a3,4(a4)
	lw	a4,4(a0)
	sw	a4,4(a5)
	sw	a5,4(a0)
	sw	a1,0(a5)
	lw	a5,0(a0)
	addi	a5,a5,1
	sw	a5,0(a0)
	ret
	.size	list_push, .-list_push
	.align	2
	.globl	list_pop
	.type	list_pop, @function
list_pop:
	mv	a5,a0
	lw	a3,4(a0)
	lw	a0,0(a3)
	lw	a4,4(a3)
	sw	a4,4(a5)
	lui	a4,%hi(.LANCHOR0)
	addi	a4,a4,%lo(.LANCHOR0)
	lw	a2,4(a4)
	sw	a2,4(a3)
	sw	a3,4(a4)
	lw	a4,0(a5)
	addi	a4,a4,-1
	sw	a4,0(a5)
	ret
	.size	list_pop, .-list_pop
	.align	2
	.globl	list_clear
	.type	list_clear, @function
list_clear:
	addi	sp,sp,-16
	sw	ra,12(sp)
	sw	s0,8(sp)
	mv	s0,a0
	lw	a5,0(a0)
	ble	a5,zero,.L5
.L7:
	mv	a0,s0
	call	list_pop
	lw	a5,0(s0)
	bgt	a5,zero,.L7
.L5:
	lw	ra,12(sp)
	lw	s0,8(sp)
	addi	sp,sp,16
	jr	ra
	.size	list_clear, .-list_clear
	.align	2
	.globl	towers_init
	.type	towers_init, @function
towers_init:
	addi	sp,sp,-16
	sw	ra,12(sp)
	sw	s0,8(sp)
	sw	s1,4(sp)
	mv	s0,a1
	sw	a1,0(a0)
	sw	zero,4(a0)
	addi	s1,a0,8
	sw	zero,8(a0)
	sw	zero,12(a0)
	sw	zero,16(a0)
	sw	zero,20(a0)
	sw	zero,24(a0)
	sw	zero,28(a0)
	ble	a1,zero,.L10
.L12:
	mv	a1,s0
	mv	a0,s1
	call	list_push
	addi	s0,s0,-1
	bne	s0,zero,.L12
.L10:
	lw	ra,12(sp)
	lw	s0,8(sp)
	lw	s1,4(sp)
	addi	sp,sp,16
	jr	ra
	.size	towers_init, .-towers_init
	.align	2
	.globl	towers_clear
	.type	towers_clear, @function
towers_clear:
	addi	sp,sp,-16
	sw	ra,12(sp)
	sw	s0,8(sp)
	mv	s0,a0
	addi	a0,a0,8
	call	list_clear
	addi	a0,s0,16
	call	list_clear
	addi	a0,s0,24
	call	list_clear
	lw	a1,0(s0)
	mv	a0,s0
	call	towers_init
	lw	ra,12(sp)
	lw	s0,8(sp)
	addi	sp,sp,16
	jr	ra
	.size	towers_clear, .-towers_clear
	.align	2
	.globl	towers_solve_h
	.type	towers_solve_h, @function
towers_solve_h:
	addi	sp,sp,-32
	sw	ra,28(sp)
	sw	s1,20(sp)
	sw	s2,16(sp)
	sw	s3,12(sp)
	mv	s1,a0
	mv	s2,a2
	mv	s3,a4
	li	a5,1
	beq	a1,a5,.L21
	sw	s0,24(sp)
	sw	s4,8(sp)
	mv	s4,a3
	addi	s0,a1,-1
	mv	a4,a3
	mv	a3,s3
	mv	a1,s0
	call	towers_solve_h
	mv	a4,s3
	mv	a3,s4
	mv	a2,s2
	li	a1,1
	mv	a0,s1
	call	towers_solve_h
	mv	a4,s3
	mv	a3,s2
	mv	a2,s4
	mv	a1,s0
	mv	a0,s1
	call	towers_solve_h
	lw	s0,24(sp)
	lw	s4,8(sp)
.L17:
	lw	ra,28(sp)
	lw	s1,20(sp)
	lw	s2,16(sp)
	lw	s3,12(sp)
	addi	sp,sp,32
	jr	ra
.L21:
	mv	a0,a2
	call	list_pop
	mv	a1,a0
	mv	a0,s3
	call	list_push
	lw	a5,4(s1)
	addi	a5,a5,1
	sw	a5,4(s1)
	j	.L17
	.size	towers_solve_h, .-towers_solve_h
	.align	2
	.globl	towers_solve
	.type	towers_solve, @function
towers_solve:
	addi	sp,sp,-16
	sw	ra,12(sp)
	addi	a4,a0,24
	addi	a3,a0,16
	addi	a2,a0,8
	lw	a1,0(a0)
	call	towers_solve_h
	lw	ra,12(sp)
	addi	sp,sp,16
	jr	ra
	.size	towers_solve, .-towers_solve
	.align	2
	.globl	towers_verify
	.type	towers_verify, @function
towers_verify:
	mv	a2,a0
	lw	a5,8(a0)
	bne	a5,zero,.L28
	lw	a0,16(a0)
	bne	a0,zero,.L29
	lw	a1,0(a2)
	lw	a5,24(a2)
	bne	a1,a5,.L30
	lw	a5,28(a2)
	beq	a5,zero,.L26
	mv	a4,a0
.L27:
	addi	a4,a4,1
	lw	a3,0(a5)
	bne	a3,a4,.L31
	lw	a5,4(a5)
	bne	a5,zero,.L27
.L26:
	li	a5,1
	sll	a5,a5,a1
	addi	a5,a5,-1
	lw	a4,4(a2)
	bne	a4,a5,.L34
.L24:
	ret
.L28:
	li	a0,2
	ret
.L29:
	li	a0,3
	ret
.L30:
	li	a0,4
	ret
.L31:
	li	a0,5
	ret
.L34:
	li	a0,6
	ret
	.size	towers_verify, .-towers_verify
	.align	2
	.globl	bench_main
	.type	bench_main, @function
bench_main:
	addi	sp,sp,-48
	sw	ra,44(sp)
	lui	a5,%hi(.LANCHOR0)
	addi	a5,a5,%lo(.LANCHOR0)
	addi	a4,a5,8
	sw	a4,4(a5)
	li	a4,7
	sw	a4,0(a5)
	sw	zero,60(a5)
	li	a4,99
	sw	a4,56(a5)
	addi	a5,a5,16
	li	a4,0
	li	a2,6
.L36:
	mv	a3,a4
	addi	a4,a4,1
	sw	a5,-4(a5)
	sw	a3,-8(a5)
	addi	a5,a5,8
	bne	a4,a2,.L36
	li	a1,7
	mv	a0,sp
	call	towers_init
	mv	a0,sp
	call	towers_clear
	mv	a0,sp
	call	towers_solve
	mv	a0,sp
	call	towers_verify
	lw	ra,44(sp)
	addi	sp,sp,48
	jr	ra
	.size	bench_main, .-bench_main
	.align	2
	.globl	bench
	.type	bench, @function
bench:
	addi	sp,sp,-16
	sw	ra,12(sp)
	li	a1,0
	li	a0,0
	call	bench_main
	lw	ra,12(sp)
	addi	sp,sp,16
	jr	ra
	.size	bench, .-bench
	.globl	g_nodePool
	.globl	g_nodeFreeList
	.bss
	.align	2
	.set	.LANCHOR0,. + 0
	.type	g_nodeFreeList, @object
	.size	g_nodeFreeList, 8
g_nodeFreeList:
	.zero	8
	.type	g_nodePool, @object
	.size	g_nodePool, 56
g_nodePool:
	.zero	56
	.ident	"GCC: (13.2.0-11ubuntu1+12) 13.2.0"
