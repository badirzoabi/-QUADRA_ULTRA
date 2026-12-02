	.file	"mem.c"
	.option nopic
	.attribute arch, "rv32i2p1_m2p0"
	.attribute unaligned_access, 0
	.attribute stack_align, 16
	.text
	.align	2
	.globl	memcpy
	.type	memcpy, @function
memcpy:
	or	a5,a1,a2
	or	a5,a0,a5
	andi	a5,a5,3
	beq	a5,zero,.L2
	add	a4,a0,a2
	add	a2,a1,a2
	mv	a5,a0
	bgeu	a0,a4,.L14
.L8:
	addi	a1,a1,1
	addi	a5,a5,1
	lbu	a4,-1(a1)
	sb	a4,-1(a5)
	bne	a1,a2,.L8
.L4:
	ret
.L14:
	ret
.L2:
	add	a6,a0,a2
	addi	a3,a0,32
	bleu	a6,a3,.L9
	mv	a4,a1
	mv	a5,a3
.L6:
	lw	t2,0(a4)
	lw	t0,4(a4)
	lw	t6,8(a4)
	lw	t5,12(a4)
	lw	t4,16(a4)
	lw	t3,20(a4)
	lw	t1,24(a4)
	lw	a7,28(a4)
	sw	t2,-32(a5)
	sw	t0,-28(a5)
	sw	t6,-24(a5)
	sw	t5,-20(a5)
	sw	t4,-16(a5)
	sw	t3,-12(a5)
	sw	t1,-8(a5)
	sw	a7,-4(a5)
	addi	a4,a4,32
	addi	a5,a5,32
	bltu	a5,a6,.L6
	addi	a2,a2,-33
	andi	a5,a2,-32
	add	a5,a3,a5
	andi	a2,a2,-32
	addi	a2,a2,32
	add	a1,a1,a2
.L5:
	bleu	a6,a5,.L4
.L7:
	addi	a1,a1,4
	addi	a5,a5,4
	lw	a4,-4(a1)
	sw	a4,-4(a5)
	bgtu	a6,a5,.L7
	ret
.L9:
	mv	a5,a0
	j	.L5
	.size	memcpy, .-memcpy
	.align	2
	.globl	memset
	.type	memset, @function
memset:
	or	a5,a0,a2
	andi	a5,a5,3
	beq	a5,zero,.L16
	add	a2,a0,a2
	mv	a5,a0
	bgeu	a0,a2,.L24
.L17:
	addi	a5,a5,1
	sb	a1,-1(a5)
	bne	a5,a2,.L17
.L18:
	ret
.L24:
	ret
.L16:
	andi	a1,a1,255
	slli	a4,a1,8
	add	a4,a4,a1
	slli	a5,a4,16
	add	a4,a4,a5
	add	a2,a0,a2
	bgeu	a0,a2,.L18
	mv	a5,a0
.L19:
	addi	a5,a5,4
	sw	a4,-4(a5)
	bgtu	a2,a5,.L19
	ret
	.size	memset, .-memset
	.ident	"GCC: (13.2.0-11ubuntu1+12) 13.2.0"
